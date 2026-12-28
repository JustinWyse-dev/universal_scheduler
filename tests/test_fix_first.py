"""Fix first (roundup/fixfirst.py; Home, round 2): the day's problems that are this role's to fix, numbered, most
urgent first. A shift someone can't make, then a lesson with no instructor, a conflict, staff, a horse, volunteers;
each booking once; nothing that has ended. Invented bookings and people only."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import fixfirst, rules, todo, ui

from .conftest import ev

DAY = date(2026, 12, 9)
WED = "2026-12-09"


def _by_id(*rows: dict) -> dict:
    return {r["event_id"]: r for r in rows}


def _hit(key: str, ids: tuple[str, ...], rule_id: str = "room_double_booked", day: str = WED) -> dict:
    return {"key": key, "rule_id": rule_id, "rule": "Room double-booked", "date": pd.Timestamp(day).date(),
            "event_ids": ids, "subject": "", "message": "Two bookings in one room.", "recommendation": "",
            "request_only": False, "severity": "conflict", "approved_by": ""}


def _day() -> dict:
    """Six bookings on Wed Dec 9, 2026, each with one problem, and the times they start."""
    return _by_id(
        ev("Sample volunteers lesson", start=f"{WED} 08:00", end=f"{WED} 09:00", event_id="vol"),
        ev("Sample horse lesson", start=f"{WED} 08:30", end=f"{WED} 09:30", event_id="horse"),
        ev("Sample staff lesson", start=f"{WED} 09:00", end=f"{WED} 10:00", event_id="staff"),
        ev("Sample room clash", start=f"{WED} 09:30", end=f"{WED} 10:30", event_id="clash1"),
        ev("Sample room clash two", start=f"{WED} 10:00", end=f"{WED} 11:00", event_id="clash2"),
        ev("Sample cycling", start=f"{WED} 14:15", end=f"{WED} 15:30", event_id="noone"),
        ev("Sample shift", start=f"{WED} 16:00", end=f"{WED} 17:00", event_id="cover"),
    )


def test_the_kinds_come_in_their_order_each_numbered_from_one():
    """Before Home, round 2 there was no Fix first: To do mixed the day's problems with the week's."""
    items = fixfirst.order(
        cover=[{"event_id": "cover", "staff_id": "pat", "who": "Pat E."}],
        needs=[{"event_id": "vol", "kind": "volunteers", "count": 2}, {"event_id": "horse", "kind": "horse", "count": 1},
               {"event_id": "staff", "kind": "staff", "count": 1}, {"event_id": "noone", "kind": "instructor"}],
        hits=[_hit("k1", ("clash1", "clash2"))], events=_day(), day=DAY, now=pd.Timestamp(f"{WED} 07:00"))
    assert [it.kind for it in items] == ["cover", "instructor", "conflict", "staff", "horse", "volunteers"]
    assert [it.n for it in items] == [1, 2, 3, 4, 5, 6]
    cover, instructor, conflict, staff, horse, vols = items
    assert cover.what == "Pat E. can't make it." and cover.mark == "✕" and cover.look == "no_instructor"
    assert instructor.head == "Sample cycling, 2:15 PM" and instructor.what == "No instructor."
    assert conflict.mark == "\u26a0\ufe0e" and conflict.hit["key"] == "k1" and conflict.what.endswith(".")
    assert conflict.event_ids == ("clash1", "clash2") and conflict.head == "Sample room clash, 9:30 AM"
    assert staff.what == "Needs 1 more staff." and staff.mark == "!"
    assert horse.what == "Needs a horse."
    assert vols.what == "Needs 2 volunteers." and vols.look == "needs"
    # Volunteers are counted, never named; no reason for not making a shift is anywhere.
    assert all("reason" not in it.what.lower() for it in items)
    # pins: each item's booking carries its number.
    assert fixfirst.pins(items) == {"cover": 1, "noone": 2, "clash1": 3, "staff": 4, "horse": 5, "vol": 6}


def test_a_booking_with_two_problems_shows_once_under_its_first_kind():
    day = _day()
    items = fixfirst.order(
        cover=[{"event_id": "noone", "staff_id": "pat", "who": "Pat E."}],
        needs=[{"event_id": "noone", "kind": "instructor"}, {"event_id": "noone", "kind": "volunteers", "count": 1}],
        hits=[_hit("k1", ("noone", "clash2"))], events=day, day=DAY, now=pd.Timestamp(f"{WED} 07:00"))
    assert [(it.kind, it.event_id) for it in items] == [("cover", "noone"), ("conflict", "clash2")]
    # A conflict whose bookings are all listed already drops out.
    items = fixfirst.order([], [{"event_id": "clash1", "kind": "staff"}, {"event_id": "clash2", "kind": "horse"}],
                           [_hit("k1", ("clash1", "clash2"))], day, DAY, now=pd.Timestamp(f"{WED} 07:00"))
    assert [it.kind for it in items] == ["conflict", "horse"]  # the conflict comes first and keeps clash1
    assert items[0].event_ids[0] == "clash1"


def test_only_the_day_shown_and_nothing_that_has_ended():
    day = _day()
    day["tomorrow"] = ev("Sample tomorrow", start="2026-12-10 09:00", end="2026-12-10 10:00", event_id="tomorrow")
    needs = [{"event_id": "vol", "kind": "volunteers"}, {"event_id": "noone", "kind": "instructor"},
             {"event_id": "tomorrow", "kind": "instructor"}]
    items = fixfirst.order([], needs, [_hit("k2", ("clash1", "clash2"), day="2026-12-10")], day, DAY,
                           now=pd.Timestamp(f"{WED} 12:00"))
    # The 8 AM lesson is over by noon; tomorrow's lesson and a hit dated tomorrow aren't today's.
    assert [it.event_id for it in items] == ["noone"]


def test_nothing_to_fix_is_an_empty_list():
    assert fixfirst.order([], [], [], {}, DAY) == [] and fixfirst.pins([]) == {}


def test_the_words_for_each_need():
    assert fixfirst.need_words("staff", 2) == "Needs 2 more staff."
    assert fixfirst.need_words("horse", 2) == "Needs 2 horses."
    assert fixfirst.need_words("volunteers", 1) == "Needs 1 volunteer."
    assert fixfirst.head_words(ev("Sample banner", all_day=True)) == "Sample banner, all day"


def test_a_head_names_its_booking_as_home_does_never_with_a_code_roundup_doesnt_know():
    """Vehicles & rooms' To fix this week read "PC ALL - Winter Club, 3:30 PM" over "Move “Winter Club” to another
    room": the head names the booking as Home and the headline do (words.title), so both say "Winter Club"."""
    club = ev("PC ALL - Winter Club", start=f"{WED} 15:30", end=f"{WED} 17:00", code="")  # an unknown code: none kept
    assert fixfirst.head_words(club) == "Winter Club, 3:30 PM"
    trip = ev("B05- Sample School pickup", start=f"{WED} 07:30", end=f"{WED} 08:30", event_type="vehicle")
    assert fixfirst.head_words(trip) == "Bus 05 · Sample School pickup, 7:30 AM"


@pytest.fixture
def no_session(monkeypatch):
    monkeypatch.setattr(ui, "dismissed", lambda: set())
    monkeypatch.setattr(todo, "_yours", lambda ctx, v: v)


def test_lodge_keeps_only_its_own_rules_hits(no_session):
    """Lodge & operations' Fix first (scope LODGE) lists only vehicles, rooms, shared equipment, lodge turnovers and
    closed rooms (ui.LODGE_RULES), never an instructor or a person's hours."""
    day = _day()
    hits = pd.DataFrame([_hit("room", ("clash1", "clash2")),
                         _hit("hours", ("staff",), rule_id="staff_double_booked"),
                         _hit("van", ("vol", "horse"), rule_id="vehicle_double_booked")],
                        columns=rules.VIOLATION_COLUMNS)
    ctx = SimpleNamespace(violations=hits, by_id=day, snap=SimpleNamespace(staff=pd.DataFrame()))
    lodge = fixfirst._hits(ctx, DAY, fixfirst.LODGE, None)
    assert sorted(h["key"] for h in lodge) == ["room", "van"]
    every = fixfirst._hits(ctx, DAY, fixfirst.PROGRAM, None)
    assert sorted(h["key"] for h in every) == ["hours", "room", "van"]
    assert set(ui.LODGE_RULES) >= {"room_closed", "vehicle_double_booked"}


def test_a_closed_room_hit_leads_with_the_booking_in_it_never_the_closure():
    """Lodge's Fix first #1 named the closure ("Unavailable: MPR2, MPR3, all day"), not the booking in the closed room
    (cp3a #22): closed is closed, so the booking is what to move, and its bar carries the pin."""
    events = _by_id(
        ev("Unavailable: MPR2, MPR3", start=f"{WED} 00:00", end=f"{WED} 23:59", event_id="shut",
           event_type=rules.CLOSURE, all_day=True, rooms=["MPR2", "MPR3"]),
        ev("Sample room booking", start=f"{WED} 10:00", end=f"{WED} 11:00", event_id="in-room", rooms=["MPR2"]))
    hit = _hit("k3", ("shut", "in-room"), rule_id="room_closed")
    [item] = fixfirst.order([], [], [hit], events, DAY, pd.Timestamp(f"{WED} 07:00"))
    assert item.event_ids[0] == "in-room" and item.head == "Sample room booking, 10:00 AM"
    assert fixfirst.pins([item]) == {"in-room": 1}
    # The booking already listed under a need: the closure alone is never a second item.
    items = fixfirst.order([], [{"event_id": "in-room", "kind": "instructor"}], [hit], events, DAY,
                           pd.Timestamp(f"{WED} 07:00"))
    assert [it.kind for it in items] == ["instructor"]
