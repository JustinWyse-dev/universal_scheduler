"""roundup/assistant.py: a person's day and week beside a choice (pure). Invented data only.

What the day panel stands on: each staff member's bookings that day, their usual hours, their time off as "Time off"
(never the entry's own words), what they said they can't make, whether a proposed time clashes by the double-booking
rule, and their week in one line with the numbers Staff & hours and My schedule show."""
from __future__ import annotations

from datetime import date, time
from types import SimpleNamespace

import pandas as pd
import pytest

from .conftest import ev, events, person, staff_df
from roundup import assistant, planning, rules
from roundup import config as C

WED = date(2026, 12, 9)
D = "2026-12-09"


def _staff():
    return staff_df(person("pat", name="Pat Example"), person("lee", name="Lee Sample"),
                    person("kim", name="Kim Invented"), person("sal", name="Sal Salaried", hourly=False),
                    person("val", role="volunteer", name="Val Helper"))


def _day(*extra):
    """Pat's Wednesday: a ski shift with a lesson inside it, an all-day duty and a cancelled lesson. Lee's whole day
    off (its entry names a reason). Kim's group, with a volunteer."""
    return events(
        ev("Ski & Snowboard shift", start=f"{D} 08:30", end=f"{D} 15:30", event_type="staff shift",
           department="Ski & Snowboard", staff=["pat"], event_id="shift"),
        ev("Ski lesson · A.B.", start=f"{D} 09:00", end=f"{D} 11:30", event_type="individual lesson",
           department="Ski & Snowboard", staff=["pat"], event_id="lesson"),
        ev("MOD: Pat", start=f"{D} 00:00", end="2026-12-10 00:00", all_day=True, event_type="duty", staff=["pat"],
           event_id="mod"),
        ev("Ski lesson · C.D.", start=f"{D} 13:00", end=f"{D} 14:00", event_type="individual lesson",
           department="Ski & Snowboard", staff=["pat"], status="cancelled", event_id="gone"),
        ev("Lee Sample OFF (dentist)", start=f"{D} 00:00", end="2026-12-10 00:00", all_day=True,
           event_type="time off", staff=["lee"], event_id="off"),
        ev("AR - Sample Group", start=f"{D} 12:45", end=f"{D} 14:00", staff=["kim", "val"], event_id="group"),
        *extra)


def _at(start: str, end: str, day: str = D) -> tuple[pd.Timestamp, pd.Timestamp]:
    return pd.Timestamp(f"{day} {start}"), pd.Timestamp(f"{day} {end}")


def _row(evs, sid, plans=None, proposed=None, day=WED):
    rows = assistant.day_rows(evs, _staff(), plans, day, [sid], proposed=proposed)
    assert len(rows) == 1
    return rows[0]


# ---------------------------------------------------------------------------
# A person's day
# ---------------------------------------------------------------------------
def test_a_row_lists_their_bookings_that_day_by_start():
    row = _row(_day(), "pat")
    assert [b.event_id for b in row.blocks] == ["shift", "lesson"]  # the cancelled lesson left out
    assert [b.event_id for b in row.all_day] == ["mod"]
    assert [b.shift for b in row.blocks] == [True, False]
    assert row.blocks[1].when == rules.fmt_range(pd.Timestamp(f"{D} 09:00"), pd.Timestamp(f"{D} 11:30"))
    assert row.ids == ["mod", "shift", "lesson"]  # what their name opens: all-day entries first
    assert row.hours == pytest.approx(7.0)  # the lesson is inside the shift (rules.staff_daily_hours)
    assert (row.name, row.role, row.department) == ("Pat Example", "instructor", "Recreation")


def test_a_booking_keeps_its_calendar_and_one_with_none_is_other():
    evs = _day()
    evs["cal"] = ["ski", "ski", "staff", "ski", "staff", "not-a-calendar"]
    assert {"ski", "staff"} <= set(C.CALENDARS)
    assert [b.cal for b in _row(evs, "pat").blocks] == ["ski", "ski"]
    assert [b.cal for b in _row(evs, "kim").blocks] == ["other"]
    assert [b.cal for b in _row(_day(), "pat").blocks] == ["other", "other"]  # no calendar column at all


def test_volunteers_are_never_a_row_and_are_only_counted():
    rows = assistant.day_rows(_day(), _staff(), None, WED, ["val", "kim", "kim"])
    assert [r.staff_id for r in rows] == ["kim"]
    assert assistant.working(_day(), _staff(), WED) == ["kim", "pat"]  # by department, then name; Lee is off
    assert assistant.volunteers_working(_day(), _staff(), WED) == 1
    assert assistant.volunteers_line(1) == "Volunteers aren't listed here. 1 has time on the shared calendars this day."
    assert assistant.volunteers_line(3) == "Volunteers aren't listed here. 3 have time on the shared calendars this day."
    assert assistant.volunteers_line(0) == ""


def test_time_off_is_time_off_never_its_entry_or_a_reason():
    row = _row(_day(), "lee")
    assert [s.words for s in row.off] == ["Time off"]
    assert row.blocks == [] and row.all_day == [] and row.cant == []  # the entry is never a booking
    row = _row(_day(), "lee", proposed=_at("10:00", "11:00"))
    said = " ".join([*(w for _, w in assistant.verdict(row)), *(s.words for s in row.off), repr(row)])
    assert "On time off then" in said and not row.free
    assert "dentist" not in said and "OFF" not in said


def _exceptions(*rows):
    return pd.DataFrame([{"staff_id": s, "day": d, "kind": "off", "status": status, "start_time": a, "end_time": b}
                         for s, d, status, a, b in rows])


def test_time_off_kept_in_roundup_approved_or_only_asked_for():
    plans = planning.Plans(availability_exceptions=_exceptions(("pat", D, "approved", "13:00", "15:00"),
                                                                ("kim", D, "proposed", None, None)))
    pat, kim = assistant.day_rows(_day(), _staff(), plans, WED, ["pat", "kim"])
    assert [s.words for s in pat.off] == [f"Time off, {rules.fmt_range(*_at('13:00', '15:00'))}"]
    assert pat.asked == []
    assert kim.off == [] and [s.words for s in kim.asked] == ["Time off asked for"]
    pat, kim = assistant.day_rows(_day(), _staff(), plans, WED, ["pat", "kim"], proposed=_at("14:00", "14:30"))
    assert pat.off_then and not pat.free
    assert kim.free and kim.asked_then
    assert assistant.verdict(kim) == [("ok", "Free then"), ("info", "Asked for time off then")]


def _patterns(*rows):
    return pd.DataFrame([{"staff_id": s, "weekday": wd, "start_time": a, "end_time": b, "effective_from": "2026-11-30",
                          "effective_to": None, "status": "approved", "submission_id": None}
                         for s, wd, a, b in rows])


def test_usual_hours_in_words_read_past_a_day_taken_off():
    plans = planning.Plans(
        availability_patterns=_patterns(("pat", 2, "08:30", "15:30"), ("kim", 0, "09:00", "17:00"),
                                        ("lee", 2, "09:00", "17:00")),
        availability_exceptions=_exceptions(("lee", D, "approved", None, None)))
    pat, kim, sal, lee = assistant.day_rows(_day(), _staff(), plans, WED, ["pat", "kim", "sal", "lee"])
    assert pat.usual == [(time(8, 30), time(15, 30))]
    assert pat.usual_words == f"Usually works {rules.fmt_range(time(8, 30), time(15, 30))}"
    assert kim.usual_words == "Usually off this day"  # hours on file, none on a Wednesday
    assert sal.usual_words == "No usual hours on file"
    # A day they took off is time off (once, though Outlook and Roundup both have it), not a day they usually have
    # off: planning.hours_on alone says [] for it.
    assert planning.hours_on(plans, "lee", WED) == []
    assert lee.usual_words == f"Usually works {rules.fmt_range(time(9, 0), time(17, 0))}"
    assert [s.words for s in lee.off] == ["Time off"]
    lee = assistant.day_rows(_day(), _staff(), plans, WED, ["lee"], proposed=_at("10:00", "11:00"))[0]
    assert assistant.verdict(lee) == [("busy", "On time off then")]
    pat = assistant.day_rows(_day(), _staff(), plans, WED, ["pat"], proposed=_at("16:00", "17:00"))[0]
    assert pat.outside and ("info", "Outside their usual hours") in assistant.verdict(pat)


def test_what_they_said_they_cant_make():
    evs = _day(ev("Ski lesson · E.F.", start=f"{D} 12:00", end=f"{D} 13:00", event_type="individual lesson",
                  staff=[], tags=[f"{planning.DECLINED_TAG}:pat"], event_id="said-no"))
    row = _row(evs, "pat")
    assert [b.event_id for b in row.cant] == ["said-no"]
    assert "said-no" not in [b.event_id for b in row.blocks]
    row = _row(evs, "pat", proposed=evs[evs["event_id"] == "said-no"].iloc[0])
    assert row.said_no and assistant.verdict(row)[0] == ("no", "Said they can't make this one")


# ---------------------------------------------------------------------------
# A proposed time: the double-booking rule
# ---------------------------------------------------------------------------
def test_a_clash_follows_the_double_booking_rule():
    evs = _day()

    def judge(start, end, **kw):
        return _row(evs, "pat", proposed=assistant.Proposed(*_at(start, end), **kw))

    row = judge("10:00", "11:00")  # another lesson while they teach one
    assert [b.event_id for b in row.clash] == ["lesson"]
    assert assistant.verdict(row) == [("busy", f"Busy then: Ski lesson · A.B., {row.clash[0].when}")]
    row = judge("12:00", "13:00")  # a lesson inside their shift is what a shift is for
    assert row.free and row.on_shift
    assert assistant.verdict(row) == [("ok", "Free then, on their shift")]
    row = judge("10:00", "12:00", event_type="staff shift")  # another shift then is a double-booking
    assert [b.event_id for b in row.clash] == ["shift"]
    assert judge("16:00", "17:00").free  # after their shift
    row = judge("09:30", "15:00")
    assert assistant.verdict(row)[0] == ("busy", f"Busy then: Ski lesson · A.B., {row.clash[0].when}")
    two = judge("08:00", "16:00", event_type="staff shift")
    two.clash.append(two.clash[0])
    assert assistant.verdict(two)[0][1].endswith(" and 1 more")


def test_the_booking_itself_its_twin_and_a_gathering_never_clash():
    evs = _day(
        ev("AR - Sample Group", start=f"{D} 12:45", end=f"{D} 14:00", staff=["pat"], event_id="ar-outlook"),
        ev("AR - Sample Group", start=f"{D} 12:45", end=f"{D} 14:00", source="salesforce", staff=[],
           event_id="ar-salesforce"),
        ev("Staff breakfast", start=f"{D} 07:00", end=f"{D} 08:00", event_type="meeting",
           calendar=C.OUTLOOK_CALENDARS[C.GATHERING_CALENDARS[0]], staff=["pat", "kim", "lee", "sal"],
           event_id="breakfast"))
    lesson = evs[evs["event_id"] == "lesson"].iloc[0].to_dict()
    row = _row(evs, "pat", proposed=lesson)
    assert row.on_this and row.clash == []
    assert assistant.verdict(row)[0] == ("ok", "On this booking")
    twin = evs[evs["event_id"] == "ar-salesforce"].iloc[0].to_dict()  # the same group, as Salesforce has it
    assert _row(evs, "pat", proposed=twin).clash == []
    other = {**twin, "event_id": "elsewhere", "source": "candidate"}  # a new time, not that booking
    assert [b.event_id for b in _row(evs, "pat", proposed=other).clash] == ["ar-outlook"]
    row = _row(evs, "pat", proposed=_at("07:15", "07:45"))
    assert row.free and [b.event_id for b in row.invited] == ["breakfast"]
    assert ("info", "Invited to Staff breakfast then") in assistant.verdict(row)


def test_all_free_and_how_many_are_busy():
    rows = assistant.day_rows(_day(), _staff(), None, WED, ["pat", "lee", "kim"])
    assert not assistant.all_free(rows, *_at("09:30", "10:00"))
    assert assistant.busy_count(rows, *_at("09:30", "10:00")) == 2  # Pat teaching, Lee on time off
    assert assistant.all_free([r for r in rows if r.staff_id == "kim"], *_at("09:30", "10:00"))
    assert assistant.busy_count(rows, *_at("16:00", "17:00")) == 1  # Lee, off all day
    assert assistant.all_free(rows[:1], *_at("16:00", "17:00"))
    # A new shift with no booking behind it (what the team panel passes: assistant._identity of it) is a shift.
    shift = assistant.Proposed(*_at("10:00", "12:00"), event_type="staff shift")
    like = assistant._identity(shift, _day())
    assert [b.event_id for b in assistant.clashing(rows[0], shift.start, shift.end, like)] == ["shift"]
    assert assistant.busy_count(rows, shift.start, shift.end, like) == 2  # Pat's own shift, Lee off
    assert assistant.busy_count([rows[2]], shift.start, shift.end, like) == 0


def test_a_proposed_time_in_any_form():
    a, b = _at("09:00", "10:00")
    assert assistant.proposal(None) is None
    assert assistant.proposal((a, b)) == assistant.Proposed(a, b, assistant.THIS)
    assert assistant.proposal((a, b, "Ski lesson · Z.Z.")).title == "Ski lesson · Z.Z."
    p = assistant.proposal({"start": a, "end": b, "event_id": "x1", "event_type": "staff shift", "title": "Shift"})
    assert (p.event_id, p.shift, p.title) == ("x1", True, "Shift")
    assert assistant.proposal(pd.Series({"start": a, "end": b})).title == assistant.THIS
    p = assistant.Proposed(a, b)
    assert assistant.proposal(p) is p


# ---------------------------------------------------------------------------
# The hours on screen
# ---------------------------------------------------------------------------
def test_the_hours_fit_as_the_calendars_time_grid_does():
    from roundup.views import calendar_view
    cases = [[], [{"start": pd.Timestamp(f"{D} 06:30"), "end": pd.Timestamp(f"{D} 07:30")}],
             [{"start": pd.Timestamp(f"{D} 16:00"), "end": pd.Timestamp(f"{D} 19:15")}],
             [{"start": pd.Timestamp(f"{D} 20:00"), "end": pd.Timestamp("2026-12-10 02:00")}],
             [{"start": pd.Timestamp("2026-12-08 22:00"), "end": pd.Timestamp(f"{D} 03:00")}],
             [{"start": pd.Timestamp(f"{D} 00:00"), "end": pd.Timestamp("2026-12-10 00:00"), "all_day": True}]]
    for recs in cases:
        assert assistant.fit_hours(recs, WED, WED) == calendar_view.fit_hours(recs, WED, WED)
    assert assistant.WORK_HOURS == calendar_view.WORK_HOURS


def test_the_hours_stretch_to_their_day_and_the_time_asked_about():
    rows = assistant.day_rows(_day(), _staff(), None, WED, ["pat", "lee"])
    assert assistant.hours(rows) == (8, 17)
    assert assistant.hours(rows, _at("18:00", "19:30")) == (8, 20)
    assert assistant.hours(rows, _at("06:45", "07:30")) == (6, 17)
    night = _day(ev("Overnight trip", start=f"{D} 20:00", end="2026-12-10 06:00", event_type="trip", staff=["pat"]))
    assert assistant.hours(assistant.day_rows(night, _staff(), None, WED, ["pat"])) == (8, 24)  # to midnight
    plans = planning.Plans(availability_patterns=_patterns(("kim", 2, "06:00", "12:00")))
    assert assistant.hours(assistant.day_rows(_day(), _staff(), plans, WED, ["kim"])) == (6, 17)


# ---------------------------------------------------------------------------
# Their week
# ---------------------------------------------------------------------------
def _week(*extra):
    """Pat's week of Mon Dec 7: a 7-hour shift Monday to Friday, so 35 hours and Saturday and Sunday off."""
    return events(*(ev("Ski & Snowboard shift", start=f"2026-12-{d:02d} 08:30", end=f"2026-12-{d:02d} 15:30",
                       event_type="staff shift", staff=["pat"], event_id=f"s{d}") for d in range(7, 12)), *extra)


def test_the_week_has_the_numbers_staff_and_hours_and_my_schedule_show():
    from roundup.views import my_schedule
    evs = _week(ev("AR - Sample Group", start="2026-12-13 10:00", end="2026-12-13 12:00", staff=["kim"]))
    monday, hours, worked = assistant.week_hours(evs, "pat", WED)
    summary = rules.staff_week_summary(evs, _staff(), [monday])
    pat = summary[summary["staff_id"] == "pat"].iloc[0]
    assert monday == date(2026, 12, 7)
    assert hours == pytest.approx(pat["hours"]) == pytest.approx(35.0)
    assert worked == pat["days_worked"] == 5
    w = assistant.week_numbers(evs, _staff(), None, "pat", WED)
    assert len(w.days_off) == pat["days_off"] == 2 and w.limit == pat["limit"] == 41
    assert my_schedule.week_hours(SimpleNamespace(snap=SimpleNamespace(events=evs)), "pat", WED) == (monday, hours, 5)
    assert assistant.week_line(evs, _staff(), None, "pat", WED) == "35 of 41 hours this week · days off Sat, Sun"


def test_the_week_in_one_line():
    staff, evs = _staff(), _week()
    line = "35 of 41 hours this week · days off Sat, Sun"
    # A lesson inside a shift they already work changes nothing, so the line says nothing about it.
    assert assistant.week_line(evs, staff, None, "pat", WED, proposed=_at("10:00", "11:00")) == line
    # A Saturday shift: more hours than the limit and fewer days off than the rules ask for.
    sat = date(2026, 12, 12)
    assert assistant.week_line(evs, staff, None, "pat", sat, proposed=_at("09:00", "16:00", "2026-12-12")) == \
        "With this booking: 42 of 41 hours this week · day off Sun · over the limit · fewer than 2 days off"
    # A time in another week leaves this one as it is.
    assert assistant.week_line(evs, staff, None, "pat", WED, proposed=_at("09:00", "16:00", "2026-12-14")) == line
    # Salaried: hours, no limit.
    sal = events(ev("Planning", start=f"{D} 09:00", end=f"{D} 10:00", event_type="meeting", staff=["sal"]))
    assert assistant.week_line(sal, staff, None, "sal", WED) == "1 hour this week · days off Mon, Tue, Thu, Fri, Sat, Sun"
    # Seen from another week, the line says which week it is.
    assert assistant.week_line(evs, staff, None, "pat", WED, today=date(2026, 12, 21)) == \
        "35 of 41 hours in the week of Mon Dec 7 · days off Sat, Sun"
    assert assistant.week_line(evs, staff, None, "pat", WED, today=date(2026, 12, 13)) == line
    # Every day worked.
    full = _week(*(ev("Ski & Snowboard shift", start=f"2026-12-{d} 08:30", end=f"2026-12-{d} 10:30",
                      event_type="staff shift", staff=["pat"]) for d in (12, 13)))
    assert assistant.week_line(full, staff, None, "pat", WED) == \
        "39 of 41 hours this week · no days off · fewer than 2 days off"
