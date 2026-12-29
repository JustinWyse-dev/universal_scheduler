"""Program schedules' week boards (Wave 16, week-boards): status-first cards with the Calendar's marks, Home's chips
over the week, the needs-an-instructor strip with Find someone, day headers that sum each day up, the Program picker
in the toolbar in place of the side list, one day at a time on a phone, today on the first screen, and the Interns
board's hours for the roles that plan only. Invented data only."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, readiness, ui
from roundup.views import calendar_view as cv
from roundup.views import programs

from .conftest import ev, events, person, staff_df
from .test_pages import errors, run_page

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy
TUE = "2026-12-15"
WEEK = [date(2026, 12, 14 + i) for i in range(7)]


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _ctx(*rows: dict, staff=("inst-a", "inst-b", "inst-c")) -> ui.Context:
    snap = data.Snapshot("sample", Path("."), events(*rows), staff_df(*(person(s) for s in staff)), pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), date(2026, 12, 15))


def _session(**kw) -> dict:
    """A Pickleball session sold in Salesforce: 6 of 8 signed up, one instructor expected and nobody on it."""
    row = dict(title="PB - Winter Session 1", start=f"{TUE} 10:30", end=f"{TUE} 12:00", event_id="pb-1",
               source="portal", event_type="session", code="PB", booked=6, capacity=8, staff_expected=1,
               staff_assigned=0, group_name="")
    row.update(kw)
    return ev(**row)


def _plain(label: str) -> str:
    return label.replace("**", "").replace("\u00a0", " ")


# ---------------------------------------------------------------------------
# a, c. Cards lead with their status, name the program and say what they need
# ---------------------------------------------------------------------------
def test_a_session_nobody_teaches_starts_no_instructor_and_names_its_program():
    ctx = _ctx(_session())
    rec = ctx.by_id["pb-1"]
    label = _plain(programs._card_label(rec, ctx))
    assert label.startswith("✕ No instructor · 10:30 AM Pickleball · Winter Session 1"), label
    assert "6 of 8 signed up" in label and "PB - " not in label
    assert "Ready" not in label


def test_sign_ups_say_what_they_count():
    assert programs._signed_up("6 of 8") == "6 of 8 signed up"
    assert programs._signed_up("6 of 8 +2 waitlist") == "6 of 8 signed up +2 waitlist"
    assert programs._signed_up("1 of 3 volunteers") == "1 of 3 volunteers"


def test_a_staff_gap_needs_more_staff_and_is_never_a_conflict_mark():
    row = _session(staff=["inst-a"], staff_expected=3, staff_assigned=2)
    assert programs._staff_gap(row, object()) == "! Needs 1 more staff"
    ctx = _ctx(row)
    label = _plain(programs._card_label(ctx.by_id["pb-1"], ctx))
    assert label.startswith("! Needs 1 more staff · 10:30 AM Pickleball"), label
    assert label.count("Needs 1 more staff") == 1  # the status says it; the gap isn't said twice
    assert "⚠︎" not in label and "of 3 staff" not in label


def test_a_conflict_sits_beside_the_status_and_never_with_ready(monkeypatch):
    row = _session(staff=["inst-a"], staff_expected=1, staff_assigned=1)
    ctx = _ctx(row)
    monkeypatch.setattr(ui.Context, "conflict_ids", property(lambda self: {"pb-1"}))
    label = _plain(programs._card_label(ctx.by_id["pb-1"], ctx))
    # It leads with the conflict, its status (cp3a #1: it ended the card, after the time and the place).
    assert label.startswith("⚠︎ Conflict · 10:30 AM Pickleball") and "Ready" not in label, label
    # A vehicle the booking rides in that is double-booked is said on the program's own card.
    label = _plain(programs._card_label(ctx.by_id["pb-1"], ctx, vehicles={"pb-1": "Bus 05"}))
    assert "⚠︎ Conflict: Bus 05 is double-booked" in label


def test_a_vehicle_double_booking_reaches_the_program_it_carries(monkeypatch):
    trip = ev("B05 - Pickleball Tournament", f"{TUE} 09:00", f"{TUE} 15:00", event_id="trip-1",
              event_type="vehicle", vehicles=["B05"], code="")
    other = ev("B05 - Other trip", f"{TUE} 10:00", f"{TUE} 11:00", event_id="trip-2", event_type="vehicle",
               vehicles=["B05"], code="")
    program = _session(start=f"{TUE} 10:30", end=f"{TUE} 12:00")
    ctx = _ctx(trip, other, program)
    hits = pd.DataFrame([{"rule_id": "vehicle_double_booked", "subject": "Bus 05", "event_ids": ("trip-1", "trip-2")}])
    monkeypatch.setattr(ui, "active_violations", lambda c, include_checks=False: hits)
    monkeypatch.setattr(programs.rules, "same_trip", lambda a, b: a["event_id"] == "trip-1" and b["event_id"] == "pb-1")
    found = programs._vehicle_hits(ctx, [ctx.by_id["pb-1"]])
    assert found == {"pb-1": "Bus 05"}


def test_a_bare_context_gives_the_time_and_title_only():
    row = {"all_day": False, "start": pd.Timestamp(f"{TUE} 10:30"), "title": "AR - Sample Group",
           "status": "confirmed", "staff_expected": None, "staff_assigned": None}
    assert programs._card_label(row, object()) == "**10:30\u00a0AM** AR - Sample Group"


# ---------------------------------------------------------------------------
# b. The chips count what the Calendar counts, in Home's words
# ---------------------------------------------------------------------------
def test_the_chips_count_what_calendar_view_counts_for_the_same_records():
    rows = [_session(), _session(event_id="pb-2", start=f"{TUE} 13:00", end=f"{TUE} 14:00", staff=["inst-a"],
                                 staff_expected=1, staff_assigned=1)]
    ctx = _ctx(*rows)
    records = [ctx.by_id["pb-1"], ctx.by_id["pb-2"]]
    got = cv.chip_counts(records, ctx)
    mine = programs._chip_numbers(records, ctx)
    assert mine["no_instructor"] == got[readiness.NO_INSTRUCTOR] == 1
    assert mine["ready"] == got[readiness.READY] == 1
    assert mine["need_people"] == got[readiness.NEEDS] and mine["conflicts"] == got[cv.CONFLICT]
    assert programs._worst_words(records, ctx) == "✕\u00a01 needs an instructor"
    assert programs._worst_words([ctx.by_id["pb-2"]], ctx) == "✓ all ready"
    assert programs._worst_words([], ctx) == "nothing this week"


def test_the_pickers_count_says_this_week_and_leaves_out_what_has_ended():
    """The picker's count says its scope, as the Short strip's "Short today" and the Audit's "in the next 14 days"
    do, and a lesson that ended without an instructor needs nobody now (cp3a #45: "✕ 12 need an instructor" counted
    days gone by, beside a strip's "✕ 2" for today)."""
    def placed(*rows):  # each booking on its calendars, as data.load_snapshot places them
        ctx = _ctx(*rows)
        ctx.snap.events = programs.calendars.assign(ctx.snap.events, ctx.snap.staff)
        return ctx

    ended = _session(event_id="pb-0", start="2026-12-14 10:30", end="2026-12-14 12:00")  # Monday, before NOW
    ctx = placed(ended, _session())
    key = ctx.snap.events.set_index("event_id").at["pb-1", "cal"]
    assert programs._picker_words(ctx, WEEK[0], [key])[key] == "✕\u00a01 needs an instructor this week"
    assert programs._picker_words(placed(ended), WEEK[0], [key])[key] == "nothing left this week"
    # Another week says its count without "this week", and leaves nothing out.
    ahead = _session(event_id="pb-2", start="2026-12-22 10:30", end="2026-12-22 12:00")
    assert programs._picker_words(placed(ahead), date(2026, 12, 21), [key])[key] == "✕\u00a01 needs an instructor"


def test_a_program_whose_bookings_still_to_come_need_no_staffing_is_never_nothing_left():
    """cp3a layout check: Group estimates read "nothing left this week" beside estimates still to come, since nothing on
    it is a staffed program. "nothing left this week" is for a program all of whose week has ended; one with bookings
    still to come that need no staffing (here an offering nobody has booked) gives its name alone."""
    def placed(*rows):
        ctx = _ctx(*rows)
        ctx.snap.events = programs.calendars.assign(ctx.snap.events, ctx.snap.staff)
        return ctx

    ended = _session(event_id="pb-0", start="2026-12-14 10:30", end="2026-12-14 12:00")  # Monday, before NOW
    unbooked = _session(event_id="pb-3", start="2026-12-17 10:30", end="2026-12-17 12:00", booked=0)  # Thursday
    ctx = placed(ended, unbooked)
    key = ctx.snap.events.set_index("event_id").at["pb-3", "cal"]
    assert programs._picker_words(ctx, WEEK[0], [key])[key] == ""
    assert programs._program_choice(key, programs._picker_words(ctx, WEEK[0], [key])) == C.CALENDARS[key]["label"]
    assert programs._picker_words(placed(ended), WEEK[0], [key])[key] == "nothing left this week"


def test_the_week_board_draws_home_chips_and_filters_with_them(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    keys = {b.key for b in at.button}
    cards = [b for b in at.button if (b.key or "").startswith("evb-rec-")]
    assert cards
    # Home's chips' look (chips.css on the prog_chips key), never the Calendar's legend.
    css = " ".join(h.proto.body for h in at.get("html"))
    assert ".st-key-prog_chips_pick button:nth-of-type(1)" in css and ".st-key-cal_chips button:nth-of-type" not in css
    assert "prog_show_all" not in keys


def test_picking_a_chip_keeps_only_its_cards(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    before = [b for b in at.button if (b.key or "").startswith("evb-rec-") and "-span-" not in (b.key or "")]
    at.session_state["prog_show"] = ["ready"]
    at.session_state["prog_show_for"] = "rec"
    at.run()
    assert errors(at) == []
    after = [b for b in at.button if (b.key or "").startswith("evb-rec-") and "-span-" not in (b.key or "")]
    assert 0 < len(after) < len(before)
    assert all("-sg" in b.key for b in after), [b.key for b in after]  # only the ready ones
    assert "prog_show_all" in {b.key for b in at.button}
    at.button(key="prog_show_all").click().run()
    assert at.session_state["prog_show"] == []
    assert len([b for b in at.button if (b.key or "").startswith("evb-rec-") and "-span-" not in (b.key or "")]) \
        == len(before)


# ---------------------------------------------------------------------------
# d. The Program picker lists what the side list listed (Wave 15's rule for whom)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["Program manager", "Staff member", "Volunteer"])
def test_the_picker_lists_the_programs_the_side_list_listed(monkeypatch, role):
    at = run_page(monkeypatch, "programs", role=role, query={"day": TUE})
    assert errors(at) == []
    options = at.selectbox(key="prog_pick").options
    ctx_plans = role not in programs.PERSONAL
    side = [k for keys in programs.calendars.groups().values() for k in keys
            if k != "other" and (k not in programs._PLANNER_CALS or ctx_plans)]
    labels = [programs.calendars.label(k) for k in side]
    assert [o.split(" · ")[0] for o in options] == labels
    assert ("staff" in side) is ctx_plans
    # The side list is gone from a computer: the picker sits in the toolbar.
    assert not [b for b in at.button if (b.key or "").startswith("prognav_")]


def test_picking_a_program_opens_it(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Leadership", query={"cal": "rec", "day": TUE})
    at.selectbox(key="prog_pick").set_value("lodge").run()
    assert errors(at) == [] and at.session_state["prog_cal"] == "lodge"


def test_each_choice_says_the_programs_worst_count():
    assert programs._program_choice("rec", {"rec": "✕ 1 needs an instructor"}) == \
        f"{C.CALENDARS['rec']['label']} · ✕ 1 needs an instructor"
    assert programs._program_choice("rec", {}) == C.CALENDARS["rec"]["label"]


def test_a_picked_choice_shows_whole_in_its_one_line_box():
    """cp3a layout check: the picked choice is drawn in a one-line box that can't wrap, and "Group estimates (not
    booked) · nothing left this week" ran 32 px past it at 1366 px. A choice longer than PICKER_CHARS (measured in the
    browser) drops the name's words in brackets, then its count's "this week"; one that fits stays whole."""
    from roundup.views import chips
    assert programs._program_choice("estimates", {"estimates": "nothing left this week"}) == \
        "Group estimates · nothing left this week"
    assert programs._program_choice("slcsd", {"slcsd": chips.label("no_instructor", 12) + " this week"}) == \
        "SLC School District · ✕\u00a012 need an instructor"
    assert programs._program_choice("rec", {"rec": chips.label("no_instructor", 1) + " this week"}) == \
        "Recreation · ✕\u00a01 needs an instructor this week"
    # Every program, with the longest words its count can take, fits.
    longest = [chips.label(kind, 12) + " this week" for kind in chips.PROBLEMS]
    longest += ["nothing left this week", "out of season", "✓ all ready", chips.label("no_instructor", 112)]
    for k in C.CALENDARS:
        for said in longest:
            assert len(programs._program_choice(k, {k: said})) <= programs.PICKER_CHARS, (k, said)


def test_with_the_easier_to_read_font_each_choice_is_a_name(monkeypatch):
    """The easier-to-read font is wider and spaces its letters: as with larger text, the picked choice would be cut
    off in its one-line box, so each choice is the program's name alone."""
    from roundup import access
    monkeypatch.setattr(ui, "is_phone", lambda: False)
    shown = {}
    monkeypatch.setattr(programs.st, "session_state", {})
    monkeypatch.setattr(programs.st, "selectbox", lambda *a, **kw: shown.update(kw))
    monkeypatch.setattr(programs.st, "html", lambda *a, **kw: None)
    monkeypatch.setattr(programs, "_programs_for", lambda ctx: ["estimates", "rec"])
    monkeypatch.setattr(programs, "_picker_words", lambda ctx, monday, keys: {k: "nothing left this week" for k in keys})
    monkeypatch.setattr(ui, "settings", lambda: access.Settings(readable=True))
    programs._program_picker(object(), "rec", WEEK[0])
    assert shown["format_func"]("estimates") == "Group estimates"
    monkeypatch.setattr(ui, "settings", lambda: access.Settings())
    programs._program_picker(object(), "rec", WEEK[0])
    assert shown["format_func"]("estimates") == "Group estimates · nothing left this week"


def test_with_larger_text_each_choice_is_a_name_short_enough_to_show_whole(monkeypatch):
    """A picked choice is drawn in a one-line box that can't wrap: with larger text (or on a phone) each choice is
    the program's name alone, without its words in brackets (layout_check found "Group estimates (not booked)" cut
    off at 375 and 768 px with extra-large text)."""
    from streamlit.testing.v1 import AppTest

    from roundup import access

    from .test_pages import RUNNER
    assert programs.picker_name("estimates") == "Group estimates"
    assert programs.picker_name("ski") == C.CALENDARS["ski"]["label"]
    assert max(len(programs.picker_name(k)) for k in C.CALENDARS) <= 20
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "programs")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Program manager"
    at.session_state[ui.ACCESS_KEY] = access.Settings(text="xlarge")
    at.query_params["cal"] = "estimates"
    at.query_params["day"] = TUE
    at.session_state[ui.RUNS_KEY] = 1
    at.run()
    assert errors(at) == []
    picker = at.selectbox(key="prog_pick")
    assert picker.value == "estimates" and "Group estimates" in picker.options
    assert not [o for o in picker.options if "(" in o or " · " in o]


# ---------------------------------------------------------------------------
# e. The caption and the tailoring note are gone: the chips are the key
# ---------------------------------------------------------------------------
def test_no_caption_says_click_a_card(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    words = " ".join([c.value for c in at.caption] + [m.value for m in at.markdown])
    assert "Click a card for details" not in words and "uses the standard week" not in words
    assert not hasattr(programs, "_tailor_note")


# ---------------------------------------------------------------------------
# Day headers: the day over its summary, today outlined in navy
# ---------------------------------------------------------------------------
def test_a_day_header_sums_the_day_up_and_marks_today():
    line = cv.DayLine(lessons=6, red=1)
    head = programs._day_heading(date(2026, 12, 15), date(2026, 12, 15), line, 6)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", head)).replace("\u00a0", " ").split())
    assert "Tue Dec 15" in text and "6 lessons · ✕ 1 needs an instructor" in text
    assert "rb-wk-today" in head and "today" in text
    other = programs._day_heading(date(2026, 12, 16), date(2026, 12, 15), cv.DayLine(lessons=2), 2)
    assert "rb-wk-today" not in other and "All ready" in html.unescape(other).replace("\u00a0", " ")
    css = programs.WEEK_CSS
    assert ".rb-wkhead.rb-wk-today { border-color: var(--rb-heading); }" in css
    assert "#C75B12" not in css.upper() and "orange" not in css.lower()


def test_a_closed_day_says_so_and_never_counts_the_closure_as_a_booking(monkeypatch):
    """Closed is closed (cp3a #1): Sun Dec 20's header read "1 booking" for "CLOSED - Building maintenance". It says
    the closure in words (resday.closed_words) on its head, and the closure gets no card of its own under it (Wave 22
    lead: the card only said it again, in the program's color), never "CLOSED -" either."""
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": "2026-12-20"})
    assert errors(at) == []
    heads = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.value)).replace("\u00a0", " ").split())
             for m in at.markdown if "rb-wkhead" in m.value]
    [sunday] = [h for h in heads if h.startswith("Sun Dec 20")]
    assert "Closed" in sunday and "booking" not in sunday, sunday
    cards = [b.label for b in at.button if (b.key or "").startswith("evb-rec-")]
    assert not [c for c in cards if "CLOSED -" in c], cards
    assert not [c for c in cards if "building maintenance" in c.lower()], cards


def test_a_closure_said_on_the_head_has_no_card_but_a_rooms_closure_keeps_its_own():
    day = date(2026, 12, 20)
    rows = pd.DataFrame([
        {"event_id": "c1", "event_type": "closure", "rooms": [], "start": pd.Timestamp("2026-12-20 00:00"),
         "end": pd.Timestamp("2026-12-21 00:00"), "title": "CLOSED - Building maintenance"},
        {"event_id": "c2", "event_type": "closure", "rooms": ["MPR2"], "start": pd.Timestamp("2026-12-20 00:00"),
         "end": pd.Timestamp("2026-12-21 00:00"), "title": "CLOSED - MPR2: floor refinishing"},
        {"event_id": "b1", "event_type": "program", "rooms": ["MPR3"], "start": pd.Timestamp("2026-12-20 09:00"),
         "end": pd.Timestamp("2026-12-20 10:00"), "title": "AR - Morning Group"}])
    kept = programs.said_on_head(rows, day, "Closed: Building maintenance")
    assert list(kept["event_id"]) == ["c2", "b1"]
    assert list(programs.said_on_head(rows, day, "")["event_id"]) == ["c1", "c2", "b1"]  # a day that isn't closed


def test_the_week_has_seven_days_across_beside_the_menu_at_1366():
    """At 1366 px beside the menu the board is about 58rem wide: seven days of 7.5rem fit."""
    assert programs.WEEK_7_REM <= 7 * 7.5 + 6 * 0.5
    assert f"@container (max-width: {programs.WEEK_7_REM}rem)" in programs.WEEK_CSS


# ---------------------------------------------------------------------------
# f. A phone: one day at a time
# ---------------------------------------------------------------------------
def test_a_phone_gets_seven_day_buttons_and_one_days_cards(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    assert at.session_state["prog_wk_day"] == date(2026, 12, 15)
    days = [w for w in at.get("button_group") if getattr(w, "key", "") == "prog_wk_day"]
    assert len(days) == 1 and len(days[0].options) == 7
    heads = [m.value for m in at.markdown if "rb-wkhead" in m.value]
    assert len(heads) == 1 and "Dec" in heads[0] and "15</b>" in heads[0]
    assert not [h for h in at.get("html") if "st-key-rb_week_days" in h.proto.body and "nth-child" in h.proto.body]
    # Another day: its cards, still one day.
    days[0].set_value(date(2026, 12, 16)).run()
    assert errors(at) == []
    heads = [m.value for m in at.markdown if "rb-wkhead" in m.value]
    assert len(heads) == 1 and "16</b>" in heads[0]


def test_a_phones_chips_fold_and_the_strip_is_one_line_before_the_days_cards(monkeypatch):
    """At 375 px the chips fold into one Filters pop-over and the strip of bookings with nobody teaching is one line
    ("✕ 2 need an instructor · Show", Wave 22) beside it, its list only once opened; the things running all week
    follow the day's cards, so the first card is on the first screen."""
    assert not hasattr(programs, "PHONE_CHIPS_CSS")
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    for cal, tab in (("rec", ""), ("equestrian", "week")):
        query = {"cal": cal, "day": TUE, **({"tab": tab} if tab else {})}
        at = run_page(monkeypatch, "programs", role="Program manager", query=query)
        assert errors(at) == []
        marks = [m.value for m in at.markdown]
        head = next(i for i, m in enumerate(marks) if "rb-wkhead" in m)
        assert all(i > head for i, m in enumerate(marks) if "rb-allday-label" in m)  # Running this week: under it
        keys = [b.key or "" for b in at.button]
        if "prog_need_fold" not in keys:
            continue
        assert not [k for k in keys if k.startswith("prog_find_")]  # folded: no list until it is opened
        cards = [i for i, k in enumerate(keys) if k.startswith("evb-")]
        assert keys.index("prog_need_fold") < min(cards)
        at.button(key="prog_need_fold").click().run()
        keys = [b.key or "" for b in at.button]
        finds = [i for i, k in enumerate(keys) if k.startswith("prog_find_")]
        assert finds and max(finds) < min(i for i, k in enumerate(keys) if k.startswith("evb-"))
        assert at.button(key="prog_need_fold").label.endswith("· Hide")
        return
    pytest.skip("no booking with nobody teaching in the sample's week")


def test_a_phone_has_no_needs_attention_strip_over_the_week(monkeypatch):
    """At 375 x 812 the first card wasn't on the first screen (cp3a #5): Program schedules has no Needs attention
    strip, since the week's chips count the same problems; since Wave 23 a computer has none either (ui.STRIP_PAGES)."""
    def strip(at) -> list[str]:
        return [str(b.key) for b in at.button
                if str(b.key or "").startswith(("rb_strip_r_", "rb_strip_o_", "rb_strip_conf"))] + \
            [m.value for m in at.markdown if "Needs attention" in m.value]

    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == [] and strip(at) == []
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == [] and strip(at) == []


def test_a_phone_day_button_carries_its_worst_mark():
    lines = {date(2026, 12, 15): cv.DayLine(lessons=3, red=1), date(2026, 12, 16): cv.DayLine(lessons=2)}
    assert programs._LEVEL_MARK[lines[date(2026, 12, 15)].level] == "✕"
    assert programs._LEVEL_MARK[lines[date(2026, 12, 16)].level] == "✓"


# ---------------------------------------------------------------------------
# g. Equestrian's Week: a check, never a conflict mark
# ---------------------------------------------------------------------------
def test_equestrian_week_says_times_differ_as_a_check(monkeypatch):
    sync = pd.DataFrame([{"date": date(2026, 12, 15), "status": "times differ", "sheet_event_id": "eq-1",
                          "outlook_event_id": "ol-1"},
                         {"date": date(2026, 12, 15), "status": "same", "sheet_event_id": "eq-2",
                          "outlook_event_id": "ol-2"}])
    ctx = _ctx(_session())
    monkeypatch.setattr(ctx.snap, "eq_sync", sync, raising=False)
    checks = programs._eq_checks(ctx)
    assert checks == {"eq-1": "ⓘ Times differ", "ol-1": "ⓘ Times differ"}
    rec = {**ctx.by_id["pb-1"], "event_id": "eq-1"}
    label = programs._card_label(rec, ctx, checks=checks)
    assert "ⓘ Times differ" in label and "⚠︎ Times differ" not in label


def test_equestrian_week_draws_with_its_checks(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "equestrian", "tab": "week",
                                                                          "day": TUE})
    assert errors(at) == []
    labels = " ".join(b.label for b in at.button if (b.key or "").startswith("evb-"))
    assert "⚠︎ Times differ" not in labels and "⚠︎ Only in Outlook" not in labels


# ---------------------------------------------------------------------------
# h. Find someone on the strip opens the Assign pop-up for that booking
# ---------------------------------------------------------------------------
def test_find_someone_opens_fill_for_that_booking(monkeypatch):
    from roundup.views import assign, fill
    opened = []
    if hasattr(fill, "open_fill"):
        monkeypatch.setattr(fill, "open_fill", lambda eid, kind="staff", **kw: opened.append((eid, kind, kw)))
    else:
        monkeypatch.setattr(assign, "_open_assign", lambda eid, kind="staff", *a, **kw: opened.append((eid, kind, kw)))
    programs._find_someone("pb-1")
    assert opened == [("pb-1", "staff", {"page": programs.PAGE})]


def test_the_strip_names_what_needs_an_instructor_and_opens_the_assign_pop_up(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    finds = [b for b in at.button if (b.key or "").startswith("prog_find_")]
    if not finds:
        pytest.skip("the sample's Recreation week has no booking with nobody teaching")
    assert all(b.label.endswith("Find someone") for b in finds)
    assert not any(re.match(r"^[A-Z]{2,4} - ", b.label) for b in finds)
    finds[0].click().run()
    assert errors(at) == []
    assert at.session_state["_rb_assign"]  # the Assign pop-up's own session entry, for that booking


# ---------------------------------------------------------------------------
# Today on the first screen: the days before today's row fold away
# ---------------------------------------------------------------------------
def test_the_rows_start_with_the_row_that_holds_today():
    sat = date(2026, 12, 19)
    assert programs.fold_rows(WEEK, sat) == {4: 4, 2: 4, 1: 5}
    assert programs.fold_rows(WEEK, date(2026, 12, 14)) == {}  # Monday: today's row is the first
    assert programs.fold_rows(WEEK, date(2026, 12, 15)) == {1: 1}
    assert programs.fold_rows(WEEK, date(2026, 12, 28)) == {}  # another week shows every day
    assert programs.early_label(WEEK, 4, False) == "Earlier this week (Mon\u2013Thu) · Show"
    assert programs.early_label(WEEK, 1, True) == "Earlier this week (Mon) · Hide"


def test_the_fold_toggle_shows_and_is_remembered(monkeypatch):
    sent = []
    monkeypatch.setattr(programs.st, "html", lambda body, **kw: sent.append(("css", body)))
    monkeypatch.setattr(programs.st, "button", lambda label, **kw: sent.append((kw["key"], label)))
    monkeypatch.setattr(programs.st, "session_state", {})
    programs._fold_week(WEEK, date(2026, 12, 19))
    buttons = dict(x for x in sent if x[0] != "css")
    assert buttons == {"prog_early_4": "Earlier this week (Mon\u2013Thu) · Show",
                       "prog_early_2": "Earlier this week (Mon\u2013Thu) · Show",
                       "prog_early_1": "Earlier this week (Mon\u2013Fri) · Show"}
    css = next(b for k, b in sent if k == "css")
    assert ("@container (37.5rem < width <= 55.5rem) { .st-key-prog_early_4 { display: block !important; } "
            '.st-key-rb_week_days [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(-n+4) '
            "{ display: none !important; } }") in css
    assert "@container (width <= 18.5rem)" in css and ":nth-child(-n+5)" in css
    # Shown: remembered for the session, every day back, and the toggle says Hide.
    programs._toggle_early()
    assert programs.st.session_state[programs.EARLY_KEY] is True
    sent.clear()
    programs._fold_week(WEEK, date(2026, 12, 19))
    assert all(label.endswith("· Hide") for k, label in sent if k != "css")
    assert "nth-child(-n+" not in next(b for k, b in sent if k == "css")
    sent.clear()
    programs._fold_week(WEEK, date(2026, 12, 28))  # another week: every day as now
    assert sent == []


def test_a_board_of_days_marks_today_and_folds_the_days_before_where_it_doesnt_fit(monkeypatch):
    import contextlib
    sent, drawn = [], []
    monkeypatch.setattr(programs.st, "html", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(programs.st, "button", lambda *a, **kw: sent.append(kw.get("key")))
    monkeypatch.setattr(programs.st, "container", lambda **kw: (sent.append(kw.get("key")), contextlib.nullcontext())[1])
    monkeypatch.setattr(programs.st, "session_state", {})
    programs.board_fold(WEEK, date(2026, 12, 19), "lodge", lambda: drawn.append("board"))
    css = " ".join(x for x in sent if x and x.startswith("<style>"))
    assert drawn == ["board"] and "rb_foldbox_lodge" in sent and "prog_early_b_lodge" in sent
    assert ".st-key-rb_foldbox_lodge { container-type: inline-size; }" in css
    assert "thead th:nth-child(7) { color: var(--rb-heading)" in css
    fits = programs.BOARD_FITS_REM["lodge"]
    assert f"@container (max-width: {fits}rem) {{ .st-key-prog_early_b_lodge {{ display: block !important; }}" in css
    assert ".rb-board thead th:nth-child(-n+6):not(:first-child)" in css
    assert "tbody tr:not(.rb-section) > td:nth-child(-n+6) { display: none !important; }" in css
    sent.clear()
    drawn.clear()
    programs.board_fold(WEEK, date(2026, 12, 28), "lodge", lambda: drawn.append("board"))  # another week
    assert drawn == ["board"] and not [x for x in sent if x and (x.startswith("<style>") or x.startswith("prog_"))]


def test_the_horses_board_folds_like_the_other_boards(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "equestrian", "tab": "horses",
                                                                          "day": TUE})
    assert errors(at) == []
    if not [m for m in at.markdown if "Horse schedule" in m.value or "rb-board" in m.value]:
        pytest.skip("no horses on the session sheet this week")
    css = " ".join(h.proto.body for h in at.get("html"))
    assert ".st-key-rb_foldbox_horses { container-type: inline-size; }" in css
    assert f"@container (max-width: {programs.BOARD_FITS_REM['horses']}rem)" in css


# ---------------------------------------------------------------------------
# The Interns board's weekly hours: only for the roles that plan
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role,shown", [("Program manager", True), ("Leadership", True), ("Staff member", False),
                                        ("Volunteer", False)])
def test_interns_hours_show_only_to_the_roles_that_plan(monkeypatch, role, shown):
    at = run_page(monkeypatch, "programs", role=role, query={"cal": "interns", "day": TUE})
    assert errors(at) == []
    boards = [m.value for m in at.markdown if "Intern schedule" in m.value]
    if not boards:
        pytest.skip("no interns on the board this week")
    assert ("<th scope='col'>Hours</th>" in boards[0]) is shown
    assert (" h</strong>" in boards[0]) is shown
