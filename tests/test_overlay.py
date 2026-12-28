"""Home's Time blocks grid (roundup/overlay.py): each booking once, and a session's sign-ups on its own group.

Every name, session and booking here is invented.
"""
from __future__ import annotations

from datetime import date

from roundup import calendars, overlay, twins
from tests.conftest import WED, ev, events

DAY = date(2026, 12, 9)
AT = (f"{WED} 15:45", f"{WED} 17:00")


def session(title="IC - Winter Session 1", at=AT, **kw) -> dict:
    """The Adventure Schedule's entry: it says who teaches."""
    return ev(title, *at, calendar="Adventure Schedule", event_type="session", **kw)


def group(title="IC - Sample Scout Troop", at=(f"{WED} 15:30", f"{WED} 17:00"), **kw) -> dict:
    """A day group of the same program on the same calendar, a quarter of an hour earlier."""
    return ev(title, *at, calendar="Adventure Schedule", event_type="day group", **kw)


def offering(title="Indoor Climbing - Winter Session 1", at=AT, code="IC", capacity=8, booked=5, **kw) -> dict:
    """The session as Salesforce sells it: sign-ups, never an instructor."""
    return ev(title, *at, source="portal", event_type="offering", calendar="Salesforce", code=code,
              capacity=capacity, booked=booked, spots_remaining=capacity - booked, **kw)


def items(df, conflict_ids=None) -> dict:
    """event id -> the grid's item that shows it."""
    o = overlay.build(calendars.assign(df), DAY, conflict_ids)
    return {i: it for _, row in o["rows"] for its in row.values() for it in its for i in it.ids}


def test_a_sessions_sign_ups_stay_on_their_own_group():
    """The same program a quarter of an hour apart: the Salesforce class is the session (twins.pairs pairs an
    offering only with a session or a camp), never the day group that happens to start first."""
    found = items(events(group(event_id="group", staff=["ana"]), session(event_id="session", staff=["ben"]),
                         offering(event_id="sf")))
    assert found["session"].ids == ["session", "sf"] and found["session"].small == "1 staff · 5 of 8 signed up"
    assert found["group"].ids == ["group"] and found["group"].small == "1 staff"


def test_two_offerings_sold_for_one_session_add_up():
    found = items(events(session(event_id="session", staff=["ben"]), offering(event_id="youth"),
                         offering("Indoor Climbing - Winter Session 1 (Adults)", capacity=4, booked=2, event_id="adults")))
    assert found["session"].ids[0] == "session" and sorted(found["session"].ids[1:]) == ["adults", "youth"]
    assert found["session"].small == "1 staff · 7 of 12 signed up"


def test_a_day_folded_beforehand_shows_the_same():
    """Home folds the day first (ui.Context.fold_ski: the session carries its twin's sign-ups): the grid still says
    them, and a conflict on the hidden twin still marks the session when it is passed in (ui.Context.conflict_ids)."""
    df = events(session(event_id="session", staff=["ben"]), offering(event_id="sf"))
    folded = items(twins.fold(df), {"session"})
    assert list(folded) == ["session"] and folded["session"].small == "1 staff · 5 of 8 signed up"
    assert folded["session"].conflict
    unfolded = items(df, {"sf"})
    assert unfolded["session"].conflict and unfolded["session"].small == folded["session"].small


def test_a_class_sold_with_nobody_planned_says_so_with_its_sign_ups():
    found = items(events(session(event_id="session", staff=["ben"]),
                         offering("Pickleball - Winter Session 1", at=(f"{WED} 10:30", f"{WED} 11:45"), code="PB",
                                  booked=3, event_id="lonely")))
    assert "not on the Adventure Schedule" in found["lonely"].needs and found["lonely"].small == "3 of 8 signed up"


def test_a_school_district_row_names_its_program_in_words():
    """Home's pictures name programs, not codes: the school district's "TB - ..." reads "Teambuilding · ...", and a
    sheet or Salesforce title that already says what it is stays as it is."""
    school = ev("TB - Invented Middle (sample)", source="school", calendar="SLC School District")
    sold = offering()
    said = {i: it.text for i, it in items(events(school, sold)).items()}
    assert said[school["event_id"]] == "Teambuilding \u00b7 Invented Middle (sample)"
    assert said[sold["event_id"]] == "Indoor Climbing - Winter Session 1"
