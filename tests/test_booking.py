"""Group schedules (roundup/booking.py). Invented availability only."""
from __future__ import annotations

from datetime import date

import pandas as pd

from roundup import booking
from roundup import config as C

MON, TUE = date(2026, 12, 14), date(2026, 12, 15)


def _row(d: date, start: str, end: str, status: str = "Open", reasons: str = "") -> dict:
    return {"date": d, "day": f"{d:%a}", "block": f"{start}–{end}", "start": pd.Timestamp(f"{d} {start}"),
            "end": pd.Timestamp(f"{d} {end}"), "status": status, "staff_free": 4, "staff_needed": 2,
            "portal_spots": None, "reasons": reasons}


def _avail(table: dict[str, list[dict]]):
    return lambda code: pd.DataFrame(table.get(code, []))


def test_a_group_is_never_in_two_places_at_once():
    table = {"AR": [_row(MON, "09:00", "10:15")],
             "IC": [_row(MON, "09:00", "10:15"), _row(MON, "10:30", "11:45")]}
    placed, unplaced = booking.plan_group(_avail(table), [MON], [booking.Need("AR"), booking.Need("IC")], per_day=3)
    assert list(placed["code"]) == ["AR", "IC"]
    assert list(placed["block"]) == ["09:00–10:15", "10:30–11:45"]  # Archery had only 9:00, so it went first
    assert unplaced.empty


def test_the_day_limit_and_spreading_across_days():
    table = {"IC": [_row(d, t, e) for d in (MON, TUE) for t, e in (("09:00", "10:15"), ("10:30", "11:45"))]}
    placed, _ = booking.plan_group(_avail(table), [MON, TUE], [booking.Need("IC", 2)], per_day=1)
    assert sorted(placed["date"]) == [MON, TUE]


def test_what_cannot_be_placed_says_why():
    table = {"PS": [_row(MON, "09:00", "10:15", "Blocked", "Paddle Sports isn't offered in Winter (config).")]}
    placed, unplaced = booking.plan_group(_avail(table), [MON], [booking.Need("PS")], per_day=2)
    assert placed.empty
    assert unplaced.iloc[0]["reason"] == "Paddle Sports isn't offered in Winter (config)."


def test_part_of_day_and_request_only():
    table = {"CY": [_row(MON, "09:00", "10:15", "Request only", "Needs approval."), _row(MON, "12:45", "14:00")]}
    placed, _ = booking.plan_group(_avail(table), [MON], [booking.Need("CY", 1, "morning")], per_day=2)
    assert list(placed["status"]) == ["Request only"]
    placed, _ = booking.plan_group(_avail(table), [MON], [booking.Need("CY", 1, "any")], per_day=2)
    assert list(placed["block"]) == ["12:45–14:00"]  # an open block before a request-only one


def test_drafts_are_dotted_drafts_and_checked_against_the_calendars(sample_snapshot):
    placed = pd.DataFrame([{**_row(MON, "09:00", "10:15"), "code": "AR", "program": "Archery", "part": "any",
                            "note": ""}])[booking.PLACED_COLUMNS]
    drafts = booking.draft_events(placed, "Sample Group", "camp", 12)
    assert drafts.iloc[0]["status"] == "draft" and drafts.iloc[0]["title"] == "AR - Sample Group"
    problems = booking.check_draft(sample_snapshot.events, sample_snapshot.staff, sample_snapshot.resources, drafts)
    assert all(any(str(i).startswith(booking.DRAFT_ID) for i in ids) for ids in problems["event_ids"])


def test_presets_use_known_programs_and_dates_start_on_a_weekday():
    for key, preset in C.BOOKING_PRESETS.items():
        assert preset["booking_type"] in C.GROUP_BOOKING_TYPES, key
        assert all(code in C.PROGRAMS and part in C.DAY_PARTS for code, _, part in preset["needs"]), key
    first, last = booking.preset_dates(C.BOOKING_PRESETS["day-camp-week"], date(2026, 12, 10),
                                       date(2026, 11, 30), date(2027, 1, 4))
    assert (first, last) == (MON, date(2026, 12, 18))
