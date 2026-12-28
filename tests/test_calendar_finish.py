"""The Calendar's finishing touches (Wave 17): cards that lead with one status and say the booking in words, counts
that match Home's, Agenda in time order, Month from this week, the hours opened on the first booking, Day's Staff
lanes, a ski group's lessons that need an instructor first with Find someone, Leadership's Week on what needs
attention, More filters in words, the drag's hover text out of the way and a phone's one-line Agenda.

Invented data only. AppTest runs in sample mode with data/raw pointed at an empty folder."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import access, data, people, readiness, twins, ui
from roundup import config as C
from roundup.access import Settings
from roundup.readiness import NO_INSTRUCTOR, READY
from roundup.views import calendar_view as cv

from .test_calendar_page import block_keys, by_key, errors, find_block, main_calendar, open_calendar, popovers

TUE = pd.Timestamp("2026-12-15")
MON, SUN = date(2026, 12, 14), date(2026, 12, 20)
WARN = cv.CONFLICT_MARK


@pytest.fixture(autouse=True)
def plain_settings(monkeypatch, tmp_path):
    """A computer with default settings, sample data only, Utah's clock at 10 AM on the sample's Tuesday."""
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: TUE.to_pydatetime() + timedelta(hours=10))


class FakeCtx:
    """What the calendar reads from ui.Context, with invented people."""

    def __init__(self, conflicts=(), changed=(), names_ok=False):
        self.conflict_ids = set(conflicts)
        self.changed = set(changed)
        self.volunteer_names_ok = names_ok
        self.volunteer_ids = {"v-robin", "v-kit"}
        self.roster = people.Roster(
            names={"s-sawyer": "Sawyer Tamarack", "s-wren": "Wren Gully", "v-robin": "Robin Example",
                   "v-kit": "Kit Sample"},
            roles={"s-sawyer": "instructor", "s-wren": "instructor", "v-robin": "volunteer", "v-kit": "volunteer"})
        self.snap = SimpleNamespace(mode="sample")
        self.default_day = TUE.date()

    def status(self, ev):
        return readiness.status_of(ev, self.volunteer_ids)

    def changes(self, ev):
        return [("Wren G. in place of Sawyer T.", "10:45 AM", "Program manager")] if ev["event_id"] in self.changed \
            else []


def ev(event_id="e1", hours=(9, 12), day=TUE, **kw):
    base = {"event_id": event_id, "cal": "rec", "source": "outlook", "event_type": "session",
            "status": "confirmed", "title": "AR - Sample Recovery Center", "notes": "", "staff": ["s-sawyer"],
            "staff_roles": ["instructor"], "location": "Archery Range", "all_day": False, "department": "Recreation",
            "program_code": "AR", "booked": 6, "capacity": 8, "group_name": "",
            "start": day + pd.Timedelta(hours=hours[0]), "end": day + pd.Timedelta(hours=hours[1])}
    base.update(kw)
    return base


NOBODY = dict(staff=[], staff_roles=[], notes="NOT STAFFED: needs an instructor")


# ---------------------------------------------------------------------------
# a-c. Cards
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("view", ["Day", "Work week", "Week", "Agenda"])
def test_a_card_leads_with_its_status_says_the_booking_in_words_and_has_no_tag(view):
    card = cv._fc_event(ev(), FakeCtx(), False, ui.LIGHT, view)
    text = card["title"].replace(ui.NBSP, " ")  # Agenda keeps a time and a name whole (ui.keep_together)
    lead = text.split(" · ", 1)[1] if view == "Agenda" else text  # Agenda's list starts with the calendar's name
    assert lead.startswith("✓ Ready"), text
    assert "Archery · Sample Recovery Center" in text and "AR - " not in text  # readiness.named_title
    assert "6 of 8 signed up" in text and "6 of 8 " not in text.replace("6 of 8 signed up", "")
    assert "REC" not in text and "SKI" not in text
    assert not hasattr(cv, "_tag_css")  # no calendar tag: the color bar is the key, with My calendars


@pytest.mark.parametrize("key", [NO_INSTRUCTOR, READY])
@pytest.mark.parametrize("view", list(cv.VIEWS))
def test_a_conflict_card_shows_its_mark_beside_one_status_never_ready_and_conflict(view, key):
    """cp3a #26: a booking that is otherwise Ready leads with "⚠︎" alone, never "✓ ⚠︎" (Month's "9 AM ✓ ⚠ Cycling ...",
    Week's "✓ ⚠ Conflict"); a red or orange status keeps its mark with the conflict's beside it."""
    e = ev(**(NOBODY if key == NO_INSTRUCTOR else {}))
    ctx = FakeCtx(conflicts={"e1"})
    text = cv._fc_event(e, ctx, False, ui.LIGHT, view)["title"]
    if key == READY:
        assert readiness.ICONS[READY] not in text and WARN in text, text
        if view in ("Day", "Work week", "Week"):
            assert text.startswith(f"{WARN} Conflict"), text
        if view == "Month":
            assert text.startswith(WARN), text
    else:
        assert f"{readiness.ICONS[key]} {WARN}" in text
    assert not ("Ready" in text and "Conflict" in text)
    if view != "Month":
        assert "Conflict" in text
    assert cv.status_line("✓ Ready", ctx.status(ev()), True) == f"{WARN} Conflict"
    # The chips count it as a conflict, never also as ready (its card shows no "✓").
    counts = cv.chip_counts([e], ctx)
    assert counts[cv.CONFLICT] == 1 and (counts[READY] == 0 if key == READY else counts[key] == 1)


@pytest.mark.parametrize("view", ["Day", "Work week", "Week", "Month", "Agenda"])
def test_a_closure_card_has_no_status_or_conflict_mark_and_reads_in_words(view, monkeypatch):
    """cp3a #26: 'CLOSED - MPR2: floor refinishing' read '⚠ Conflict CLOSED - MPR2: floor refinishing The Ranch'. The
    conflict is the booking's in the closed room (ui.Context.conflict_ids never holds a closure), the title reads in
    words and an all-day card's parts are joined with ' · ', never run together."""
    shut = ev("c1", title="CLOSED - MPR2: floor refinishing", event_type="closure", staff=[], staff_roles=[],
              program_code="", location="The Ranch", all_day=True, booked=None, capacity=None,
              start=TUE, end=TUE + pd.Timedelta(days=1))
    text = cv._fc_event(shut, FakeCtx(), False, ui.LIGHT, view)["title"].replace(ui.NBSP, " ")
    assert WARN not in text and "Conflict" not in text and readiness.ICONS[READY] not in text, text
    assert "MPR2 · Closed: floor refinishing" in text and "CLOSED -" not in text, text  # words.closure (Wave 22)
    if view in ("Day", "Work week", "Week"):
        assert "floor refinishing · The Ranch" in text, text
    # The context leaves a closure out of the conflict ids even when the rule's hit names it.
    hit = pd.DataFrame([{"event_ids": ["c1", "e1"], "severity": "conflict"}])
    monkeypatch.setattr(ui, "active_violations", lambda ctx: hit)
    fake = SimpleNamespace(by_id={"c1": shut, "e1": ev()}, twin_of={})
    assert ui.Context.conflict_ids.func(fake) == {"e1"}


@pytest.mark.parametrize("view", ["Day", "Work week", "Week", "Month"])
def test_a_changed_booking_leads_with_the_mark_in_its_own_text(view):
    """cp2 #27: the mark was an ::after that Week cards clipped at 1366 px; now it is the card's first character."""
    text = cv._fc_event(ev(), FakeCtx(changed={"e1"}), False, ui.LIGHT, view)["title"]
    assert text.startswith(ui.CHANGED_MARK), text
    if view != "Month":
        assert ui.CHANGED_WORDS in text
    css = cv._changed_css(ui.LIGHT)
    assert "::after" not in css and "::before" not in css


def test_no_card_style_breaks_a_word_or_cuts_its_lines():
    css = cv._css(ui.LIGHT) + cv._short_css() + cv._daygrid_css("Month") + cv._daygrid_css("Week")
    for bad in ("overflow-wrap: anywhere", "word-break: break-all", "-webkit-line-clamp", "nowrap; text-overflow"):
        assert bad not in css, bad
    # Only a single word wider than its card ends in "…" (layout_check at 768 px with extra-large text: "Scheduling"
    # was cut 9 px part-way); Month's card and the all-day row's title each mark their own lines that way.
    month = cv._daygrid_css("Month")
    assert css.count("text-overflow: ellipsis") == month.count(cv.WORD_END) + cv._daygrid_css("Week").count(cv.WORD_END)
    assert f"white-space: normal; {cv.WORD_END}" in month and f".fc .fc-daygrid-event .fc-event-title {{ {cv.WORD_END} }}" in month


def test_a_booking_flag_keeps_its_mark_with_its_word_and_an_all_day_card_holds_its_words():
    """'✎' ended a Week card's line with 'Draft' on the next; a card across several days ran its words past its first
    day's edge (layout_check: spill)."""
    hold = cv._fc_event(ev(status="hold"), FakeCtx(), False, ui.LIGHT, "Week")["title"]
    hold_flag = f"{C.STATUSES['hold']['icon']}{ui.NBSP}{C.STATUSES['hold']['label']}"
    assert hold_flag in hold
    for view in ("Week", "Work week", "Day", "Month"):
        assert ".fc .fc-daygrid-event .fc-event-main { overflow: hidden; }" in cv._daygrid_css(view)


# ---------------------------------------------------------------------------
# g. Counts by overview.is_lesson (cp2 #10)
# ---------------------------------------------------------------------------
def test_day_lines_and_the_chips_count_only_lessons_as_home_does():
    lesson = ev("e1")
    unbooked = ev("sf1", source=twins.SALESFORCE, event_type="offering", booked=0, staff=[], staff_roles=[],
                  title="AR - Open Archery")  # an offering nobody has booked isn't a lesson
    container = ev("bn1", all_day=True, staff=[], staff_roles=[], start=TUE, end=TUE + pd.Timedelta(days=1))
    ctx = FakeCtx()
    assert ctx.status(unbooked).applies  # readiness would have counted it: "? Staffing unknown"
    line = cv.day_lines([lesson, unbooked, container], TUE.date(), TUE.date(), ctx)[TUE.date()]
    assert line.lessons == 1 and line.unknown == 0
    counts = cv.chip_counts([lesson, unbooked, container], ctx)
    assert counts[readiness.UNKNOWN] == 0 and counts[READY] == 1


def test_the_chips_say_homes_words_and_start_with_on_screen():
    from roundup.views import chips
    assert cv.CHIPS_HEAD == "On screen:"
    assert cv.chip_label(NO_INSTRUCTOR, 1) == chips.label("no_instructor", 1)
    assert cv.chip_label(cv.CONFLICT, 3) == chips.label("conflicts", 3)
    assert list(cv.CHIPS[:5]) == [k for k, home in sorted(cv.HOME_KINDS.items(),
                                                          key=lambda kv: chips.ORDER.index(kv[1]))]


def test_the_quiet_zeros_never_run_over_the_calendar():
    """A zero wrapped to a line of its own ran 1rem over the calendar's top edge (Streamlit's markdown margin)."""
    css = cv.legend_css([READY])
    assert "[data-testid='stMarkdownContainer']:has(> p.rb-chips-zero" in css and "margin-bottom:0 !important" in css


# ---------------------------------------------------------------------------
# d-f. Agenda in time order, Month from this week, the hours on the first booking
# ---------------------------------------------------------------------------
def test_the_agenda_lists_in_start_order(monkeypatch):
    at = open_calendar(monkeypatch, view_role="Program manager", cal_view="Agenda")
    assert errors(at) == []
    cal = main_calendar(at)
    timed = [e["start"] for e in cal["events"] if not e.get("allDay")]
    assert len(timed) > 5 and timed == sorted(timed)
    # No problems-first reordering in a list: only a day's "N to fix" row (fix_chips' "first") comes before its times.
    assert cal["options"]["eventOrder"].startswith("first,start,")


def test_month_starts_on_this_monday_and_runs_five_weeks():
    first, last = cv._range("Month", date(2026, 12, 16))
    assert (first, last) == (MON, MON + timedelta(days=34))
    assert cv._shifted("Month", date(2026, 12, 16), 1) == date(2026, 12, 16) + timedelta(weeks=4)


def test_the_hours_open_on_the_first_booking_shown_never_a_fixed_8_am():
    wed = date(2026, 12, 16)
    early = ev("a", hours=(7, 8), day=pd.Timestamp(wed))
    later = ev("b", hours=(10, 12), day=pd.Timestamp(wed))
    now = TUE + pd.Timedelta(hours=10)
    assert cv.scroll_hour([later, early], wed, wed, (6, 22), now) == 7
    assert cv.scroll_hour([later], wed, wed, (6, 22), now) == 10
    # A trip that left the evening before counts from the start of the day shown; the grid's hours hold it.
    trip = ev("t", day=pd.Timestamp(wed) - pd.Timedelta(days=1), hours=(20, 34))
    assert cv.scroll_hour([trip, later], wed, wed, (0, 24), now) == 0
    assert cv.scroll_hour([], wed, wed, (6, 22), now) == 6
    # Today on screen: an hour before now, so the now line and what comes next are on the first screen.
    assert cv.scroll_hour([early], TUE.date(), TUE.date(), (6, 22), now) == 9


# ---------------------------------------------------------------------------
# Day's Staff lanes, the ski groups' Find someone
# ---------------------------------------------------------------------------
def test_staff_lanes_take_the_day_shown_staff_in_start_order_and_volunteers_counted():
    a = ev("a", hours=(10, 11), staff=["s-wren", "v-robin"], staff_roles=["instructor", "volunteer"])
    b = ev("b", hours=(8, 9), staff=["s-sawyer"])
    c = ev("c", hours=(9, 10), **NOBODY)
    other_day = ev("d", day=TUE + pd.Timedelta(days=1), staff=["s-sawyer"])
    args = cv.lanes_for([a, b, c, other_day], TUE.date(), FakeCtx())
    assert args["people"] == ["s-sawyer", "s-wren"]  # never a volunteer, by their first booking
    assert args["volunteers"] == 1 and args["off"] == 0
    assert [e["event_id"] for e in args["lessons"]] == ["c"] and args["program"] == "Recreation"


def test_day_lanes_draw_the_team_day_in_place_of_the_calendar(monkeypatch):
    at = open_calendar(monkeypatch, view_role="Program manager", cal_view="Day")
    assert errors(at) == [] and by_key(at.button_group, cv.DAY_MODE_KEY) is not None
    # At the start of the chips' row, never in the toolbar, which keeps to one row at 1366 px.
    assert by_key(find_block(at.main, "cal_legend").get("button_group"), cv.DAY_MODE_KEY) is not None
    assert by_key(find_block(at.main, "cal_toolbar").get("button_group"), cv.DAY_MODE_KEY) is None
    by_key(at.button_group, cv.DAY_MODE_KEY).set_value("Staff lanes").run()
    assert errors(at) == []
    assert find_block(at.main, "cal_lanes") is not None and main_calendar(at) == {}
    # Staff members don't get the switch: the Team day shows nothing to them.
    staff = open_calendar(monkeypatch, view_role="Staff member", cal_view="Day")
    assert errors(staff) == [] and by_key(staff.button_group, cv.DAY_MODE_KEY) is None


@pytest.fixture
def state(monkeypatch):
    box: dict = {}
    monkeypatch.setattr(cv.st, "session_state", box)
    return box


def test_a_ski_group_opens_with_its_lessons_that_need_an_instructor_first_with_find_someone(state, monkeypatch):
    evs = [ev("a", hours=(9, 11)), ev("b", hours=(10, 12), **NOBODY), ev("c", hours=(9, 10), **NOBODY)]
    block = {"id": "grp-1", "cal": "ski", "start": evs[0]["start"], "end": evs[0]["end"], "events": evs}
    ctx = FakeCtx()
    ctx.store, ctx.view = object(), SimpleNamespace(role="Program manager")
    ctx.can = lambda right: True
    needy = cv.needy_blocks([block], ctx)
    assert needy == {"grp-1": ["c", "b"]}  # by start
    state["k"] = {"callback": "eventClick", "eventClick": {"event": {"id": "grp-1"}}}
    cv._clicked("k", {"grp-1": block}, needy)
    assert state[cv.GROUP_KEY]["need"] == ["c", "b"] and "_rb_dialog" not in state
    cv._find_someone("c")
    assert cv.GROUP_KEY not in state and state[ui.ASSIGN]["event_id"] == "c" and state[ui.ASSIGN]["kind"] == "staff"
    # A role that doesn't assign gets Details, as before.
    ctx.view = SimpleNamespace(role="Staff member")
    assert cv.needy_blocks([block], ctx) == {}


# ---------------------------------------------------------------------------
# h, i. Leadership's Week, More filters in words; cp2 #22
# ---------------------------------------------------------------------------
def test_leaderships_week_opens_on_what_needs_attention_and_a_program_managers_does_not(monkeypatch):
    lead = open_calendar(monkeypatch, view_role="Leadership")
    assert errors(lead) == [] and lead.session_state["cal_view"] == "Week"
    picked = lead.session_state[cv.PICKED_KEY]
    assert picked and set(picked) <= set(cv.PROBLEM_CHIPS)
    by_key(lead.button, "cal_show_all").click().run()
    lead.run()
    assert lead.session_state[cv.PICKED_KEY] == []  # Show all clears it, and it stays cleared
    pm = open_calendar(monkeypatch, view_role="Program manager")
    assert errors(pm) == []
    assert not (pm.session_state[cv.PICKED_KEY] if cv.PICKED_KEY in pm.session_state else [])


def test_more_filters_say_what_they_show_with_nothing_picked(monkeypatch):
    at = open_calendar(monkeypatch, view_role="Program manager")
    assert errors(at) == []
    assert by_key(at.multiselect, "cal_prog").proto.placeholder == "All programs"
    assert by_key(at.multiselect, "cal_status").proto.placeholder == "Every kind"
    assert all("Choose" not in by_key(at.multiselect, k).proto.placeholder for k in cv.PLACEHOLDERS)
    # Programs by name, never a code alone.
    prog = by_key(at.multiselect, "cal_prog")
    assert all(readiness.program_name(k) in prog.format_func(k) for k in prog.options if readiness.program_name(k))


def test_the_hover_text_never_takes_the_pointer_or_shows_while_a_card_is_dragged():
    css = cv._peeks_css([ev()], FakeCtx(), "Week", ui.LIGHT)
    assert "pointer-events: none" in css
    assert ".fc-event-dragging" in css and ".fc-event-mirror" in css and "content: none" in css


# ---------------------------------------------------------------------------
# j. A phone
# ---------------------------------------------------------------------------
def test_a_phone_line_is_one_line_status_booking_and_place():
    e = ev(**NOBODY, rooms=["MPR3"], program_code="PB", title="PB - Q.M.", event_type="individual lesson")
    text = cv._fc_event(e, FakeCtx(), False, ui.LIGHT, "Agenda", phone=True)["title"]
    assert cv.LINE_BREAK not in text
    assert ui.keep_together("✕ NO INSTRUCTOR · Pickleball · MPR3") == text  # who is on it: in Details


def test_a_phone_opens_on_the_agenda_one_line_a_booking(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_calendar(monkeypatch, view_role="Program manager", rb_access=access.Settings(layout="phone"))
    assert errors(at) == [] and at.session_state["cal_view"] == "Agenda"
    cal = main_calendar(at)
    assert cal["events"] and all(cv.LINE_BREAK not in e["title"] for e in cal["events"])
    assert cal["options"]["displayEventEnd"] is False  # the start alone, in the time column
    assert "cal_toolbar" in block_keys(at.main)
    # The chips are in the Filters panel, first, as Home's are on a phone; picking one counts in its label.
    [panel] = [b for b in popovers(find_block(at.main, "cal_toolbar")) if str(b.proto.popover.label).startswith(cv.FILTERS)]
    assert by_key(panel.get("button_group"), cv.LEGEND_KEY) is not None
    assert block_keys(panel)[0] == "cal_phone_chips" and "cal_legend" in block_keys(panel)
    assert str(panel.proto.popover.label) == cv.FILTERS
    by_key(at.button_group, cv.LEGEND_KEY).set_value([cv.CHIPS[0]] if cv.CHIPS[0] in by_key(
        at.button_group, cv.LEGEND_KEY).options else [by_key(at.button_group, cv.LEGEND_KEY).options[0]]).run()
    assert errors(at) == []
    [panel] = [b for b in popovers(find_block(at.main, "cal_toolbar")) if str(b.proto.popover.label).startswith(cv.FILTERS)]
    assert str(panel.proto.popover.label) == f"{cv.FILTERS} (1 on)"


def test_a_phones_month_says_marks_alone_where_a_seventh_holds_no_word():
    """At 375 px Month's day is about 45 px wide: words were cut at its edge (layout_check: 241 cut) and 'December 21',
    the grid's first day, ran past it. A phone's Month card is its marks, a day's chip its mark and count."""
    nobody = cv._fc_event(ev(**NOBODY), FakeCtx(conflicts={"e1"}), False, ui.LIGHT, "Month", phone=True)
    assert nobody["title"] == f"{readiness.ICONS[NO_INSTRUCTOR]} {WARN}"
    plain = cv._fc_event(ev(event_type="meeting", staff_roles=["staff"]), FakeCtx(), False, ui.LIGHT, "Month", phone=True)
    assert plain["title"] == cv.MONTH_DOT
    assert "Archery" in cv._fc_event(ev(), FakeCtx(), False, ui.LIGHT, "Month")["title"]  # a computer keeps the words
    ctx = FakeCtx()
    chips, _ = cv.fix_chips("Month", [ev(**NOBODY), ev("e2", **NOBODY)], ctx, False, ui.LIGHT, phone=True)
    # Plain spaces: with extra-large text a seventh of 375 px held the mark, not "✕ 12" (layout_check: "✕ 1…").
    assert [c["title"] for c in chips] == [f"{readiness.ICONS[NO_INSTRUCTOR]} 2"]
    wide, _ = cv.fix_chips("Month", [ev(**NOBODY)], ctx, False, ui.LIGHT)
    assert wide[0]["title"].endswith("1 to fix")
    block = {"id": "grp-1", "cal": "ski", "start": TUE, "end": TUE + pd.Timedelta(hours=2),
             "events": [ev("a"), ev("b", **NOBODY), ev("c")]}
    assert cv._fc_block(block, ctx, False, ui.LIGHT, short=True)["title"] == \
        f"{readiness.ICONS[NO_INSTRUCTOR]} ▦ 3"


def test_months_first_day_names_its_month_short_and_a_phone_only_the_number(monkeypatch):
    opts = cv._options(FakeCtx(), "Month", TUE.date())
    assert opts["views"]["dayGridMonth"]["monthStartFormat"] == {"month": "short", "day": "numeric"}
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    assert cv._options(FakeCtx(), "Month", TUE.date())["views"]["dayGridMonth"]["monthStartFormat"] == {"day": "numeric"}


def test_an_empty_day_says_nothing_is_booked_over_the_grid():
    """Day with only an all-day banner drew an empty grid from 12 PM with no words (cp3a #52): it says "Nothing
    booked in Recreation on Sun Dec 27.", as Staff lanes does; a day with a timed booking, another view or picked
    chips say nothing more."""
    sun = date(2026, 12, 27)
    banner = {"all_day": True, "event_type": "banner"}
    lesson = {"all_day": False, "event_type": "group"}
    assert cv.nothing_booked("Day", [banner], {"rec"}, sun) == "Nothing booked in Recreation on Sun Dec 27."
    assert cv.nothing_booked("Day", [], set(C.CALENDARS), sun) == (
        "Nothing booked on Sun Dec 27 on the calendars you have switched on.")
    assert cv.nothing_booked("Day", [banner, lesson], {"rec"}, sun) == ""
    assert cv.nothing_booked("Week", [banner], {"rec"}, sun) == ""
    assert cv.nothing_booked("Day", [banner], {"rec"}, sun, picked=True) == ""
    assert "nothing_booked(view, ui.in_range(shown, first, last)" in Path(cv.__file__).read_text(encoding="utf-8")
