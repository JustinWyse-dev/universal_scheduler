"""Instructors short ahead (roundup/forecast.py): lessons booked against instructors free, per program and
half day. Invented people and lessons only; the clock is pinned (every date is passed in)."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from roundup import forecast, planning
from roundup.schema import normalize_events

SKI, EQ = "Ski & Snowboard", "Equestrian"
TODAY = date(2027, 1, 4)   # a Monday
SAT = date(2027, 1, 9)
SUN = date(2027, 1, 10)


def staff() -> pd.DataFrame:
    return pd.DataFrame([
        {"staff_id": "ash", "name": "Ash Ridge", "role": "instructor", "department": SKI},
        {"staff_id": "bay", "name": "Bay Cedar", "role": "instructor", "department": SKI},
        {"staff_id": "cy", "name": "Cy Dune", "role": "instructor", "department": SKI},       # afternoons only
        {"staff_id": "dee", "name": "Dee Fern", "role": "instructor", "department": SKI},     # nothing on file
        {"staff_id": "eli", "name": "Eli Moss", "role": "program specialist", "department": SKI},  # in a meeting
        {"staff_id": "pip", "name": "Pip Larch", "role": "volunteer", "department": SKI},
        {"staff_id": "rue", "name": "Rue Vale", "role": "instructor", "department": EQ},
    ])


def week(staff_id: str, weekday: int, start: str, end: str, n: int) -> dict:
    return {"id": n, "staff_id": staff_id, "weekday": weekday, "start_time": start, "end_time": end,
            "effective_from": "2026-12-01", "effective_to": "", "status": "approved", "submission_id": f"s{n}"}


def plans(*time_off: dict) -> planning.Plans:
    pats = pd.DataFrame([week("ash", 5, "08:00", "17:00", 1), week("bay", 5, "08:00", "17:00", 2),
                         week("cy", 5, "12:00", "17:00", 3), week("eli", 5, "08:00", "17:00", 4),
                         week("pip", 5, "08:00", "17:00", 5), week("rue", 5, "08:00", "17:00", 6)])
    exc = pd.DataFrame(list(time_off), columns=["id", "staff_id", "day", "kind", "start_time", "end_time", "status"])
    return planning.Plans(availability_patterns=pats, availability_exceptions=exc)


def off(staff_id: str, day: date, start: str = "", end: str = "") -> dict:
    return {"id": 1, "staff_id": staff_id, "day": day.isoformat(), "kind": "off", "start_time": start,
            "end_time": end, "status": "approved"}


def at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def lesson(n: int, day: date = SAT, start: str = "09:00", end: str = "11:30", staff_ids=(), **kw) -> dict:
    return {"event_id": f"ski-{day:%m%d}-{n}", "source": "ski_schedule", "title": f"Ski lesson · Q.{n}.",
            "department": SKI, "event_type": "individual lesson", "start": at(day, start), "end": at(day, end),
            "staff": list(staff_ids), "notes": "" if staff_ids else "NOT STAFFED", **kw}


def meeting() -> dict:
    return {"event_id": "mtg-1", "source": "outlook", "title": "Planning meeting", "department": SKI,
            "event_type": "meeting", "start": at(SAT, "09:00"), "end": at(SAT, "10:00"), "staff": ["eli"]}


def offering(eid: str, day: date, booked: int, dept: str = SKI, title: str = "Ski Lesson - Adaptive", **kw) -> dict:
    return {"event_id": eid, "source": "portal", "title": title, "department": dept, "event_type": "offering",
            "start": at(day, "09:00"), "end": at(day, "11:30"), "booked": booked, "staff": [], **kw}


def five_lessons(*extra: dict) -> pd.DataFrame:
    return normalize_events(pd.DataFrame([*(lesson(n) for n in range(1, 6)), meeting(), *extra]))


def saturday_morning(events: pd.DataFrame, p: planning.Plans | None = None) -> dict:
    fc = forecast.forecast(events, staff(), p if p is not None else plans(), TODAY)
    row = fc[(fc["date"] == SAT) & (fc["half"] == "AM") & (fc["department"] == SKI)]
    assert len(row) == 1
    return row.iloc[0].to_dict()


def test_five_lessons_and_two_free_instructors_is_three_short():
    r = saturday_morning(five_lessons())
    assert (r["needed"], r["free"], r["short"]) == (5, 2, 3)
    assert forecast.line(r) == "Sat AM: 3 instructors short"
    # Why the others aren't counted: one afternoons only, one in a meeting, one with nothing on file.
    assert (r["away"], r["busy"], r["unknown"], r["off"]) == (1, 1, 1, 0)
    assert forecast.detail(r) == ("5 lessons at 9:00 AM, 2 instructors free · 1 on something else then · "
                                  "1 not working then · 1 with no availability on file")
    assert forecast.line(r, program=True) == "Sat AM · Ski & Snowboard: 3 instructors short"
    assert r["event_ids"] == [f"ski-0109-{n}" for n in range(1, 6)]


def test_time_off_moves_the_number():
    events = five_lessons()
    assert saturday_morning(events, plans(off("ash", SAT)))["short"] == 4             # a day off in Roundup
    assert saturday_morning(events, plans(off("ash", SAT, "13:00", "17:00")))["short"] == 3  # afternoon only
    outlook_off = {"event_id": "off-1", "source": "outlook", "title": "Time off", "department": SKI,
                   "event_type": "time off", "start": at(SAT, "00:00"), "end": at(SUN, "00:00"), "all_day": True,
                   "staff": ["bay"]}
    r = saturday_morning(five_lessons(outlook_off), plans(off("ash", SAT)))           # and on a staff calendar
    assert (r["short"], r["off"]) == (5, 2)
    assert forecast.line(r) == "Sat AM: 5 instructors short"


def test_new_bookings_move_the_number():
    assert saturday_morning(five_lessons(lesson(6)))["short"] == 4
    # A Salesforce booking on a day the ski sheet doesn't reach yet: one lesson per booking.
    fc = forecast.forecast(five_lessons(offering("sf-sun", SUN, 3)), staff(), plans(), TODAY)
    sun = fc[(fc["date"] == SUN) & (fc["half"] == "AM")].iloc[0].to_dict()
    assert (sun["needed"], sun["free"]) == (3, 0)
    assert forecast.line(sun) == "Sun AM: 3 instructors short"


def test_each_lesson_counts_once():
    # The same bookings in Salesforce, on a day the sheet covers, add nothing; a cancelled lesson neither.
    r = saturday_morning(five_lessons(offering("sf-sat", SAT, 4), lesson(9, status="cancelled")))
    assert (r["needed"], r["short"]) == (5, 3) and "sf-sat" not in r["event_ids"]
    # The Equestrian sheet stands in for Salesforce's Equestrian offerings on the days it covers.
    eq = {"event_id": "eq-1", "source": "equestrian_schedule", "title": "Private lesson · R.T.", "department": EQ,
          "event_type": "individual lesson", "start": at(SAT, "10:00"), "end": at(SAT, "11:00"), "booked": 1,
          "staff": ["rue"]}
    fc = forecast.forecast(five_lessons(eq, offering("sf-eq", SAT, 1, dept=EQ, title="Private lesson")),
                           staff(), plans(), TODAY)
    row = fc[(fc["department"] == EQ)].iloc[0].to_dict()
    assert row["event_ids"] == ["eq-1"] and (row["needed"], row["teaching"], row["short"]) == (1, 1, 0)
    assert forecast.line(row) == "Sat AM: enough instructors"


def test_one_instructor_can_teach_lessons_one_after_another():
    events = normalize_events(pd.DataFrame([lesson(1, start="09:00", end="10:00"),
                                            lesson(2, start="10:00", end="11:00"),
                                            lesson(3, start="10:00", end="11:00")]))
    r = saturday_morning(events)
    assert (r["needed"], r["lessons"], r["short"]) == (2, 3, 0)


def test_someone_teaching_counts_even_with_nothing_on_file():
    r = saturday_morning(five_lessons(lesson(6, staff_ids=["dee"])))
    assert (r["teaching"], r["free"], r["unknown"], r["short"]) == (1, 3, 0, 3)


def test_volunteers_are_never_counted_or_named():
    events = five_lessons(lesson(6, staff_ids=["pip"]))
    r = saturday_morning(events)
    assert (r["needed"], r["free"], r["teaching"]) == (6, 2, 0)   # Pip's availability and spot don't count
    fc = forecast.forecast(events, staff(), plans(), TODAY)
    words = fc.to_string() + " ".join(forecast.detail(x) + forecast.line(x) for x in fc.to_dict("records"))
    assert "Pip" not in words and "pip" not in " ".join(map(str, fc.to_dict("records")))
    table = forecast.lesson_rows(events, r["event_ids"], staff())
    assert "Pip" not in table.to_string()
    assert table.loc[table["event_id"] == "ski-0109-6", "Instructor"].item() == "None yet"
    assert list(table.columns) == ["event_id", "Time", "Lesson", "From", "Instructors needed", "Instructor"]


def test_worst_first_and_only_the_next_14_days():
    events = five_lessons(lesson(1, day=SUN), lesson(1, day=date(2027, 1, 18)))  # Jan 18: day 15
    fc = forecast.forecast(events, staff(), plans(), TODAY)
    assert set(fc["date"]) == {SAT, SUN}
    worst = forecast.shortages(fc)
    assert [forecast.line(r) for r in worst.to_dict("records")] == ["Sat AM: 3 instructors short",
                                                                    "Sun AM: 1 instructor short"]
    assert forecast.forecast(events, staff(), plans(), TODAY, depts=[EQ]).empty
    assert forecast.shortages(forecast.forecast(normalize_events(pd.DataFrame([meeting()])), staff(), plans(),
                                                TODAY)).empty


def test_an_offering_needs_the_staff_it_expects_and_an_empty_team_is_said():
    rec = offering("sf-rec", SAT, 6, dept="Recreation", title="Adaptive climbing", staff_expected=2)
    fc = forecast.forecast(normalize_events(pd.DataFrame([rec])), staff(), plans(), TODAY)
    r = fc.iloc[0].to_dict()
    assert forecast.line(r) == "Sat AM: 2 instructors short"
    assert forecast.detail(r) == ("2 instructors needed at 9:00 AM, 0 instructors free · "
                                  "no instructors listed for this program")
    empty = offering("sf-none", SAT, 0, dept="Recreation", title="Adaptive climbing", staff_expected=2)
    assert forecast.forecast(normalize_events(pd.DataFrame([empty])), staff(), plans(), TODAY).empty
