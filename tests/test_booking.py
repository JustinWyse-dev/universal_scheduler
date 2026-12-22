"""Group schedules (roundup/booking.py). Invented availability only."""
from __future__ import annotations

import re
from datetime import date

import pandas as pd
from streamlit.testing.v1 import AppTest

from roundup import booking
from roundup import config as C
from roundup.views import availability
from tests.test_pages import RUNNER, errors, run_page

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
    table = {"PS": [_row(MON, "09:00", "10:15", "Blocked", "Paddle Sports runs in Summer only.")]}
    placed, unplaced = booking.plan_group(_avail(table), [MON], [booking.Need("PS")], per_day=2)
    assert placed.empty
    assert unplaced.iloc[0]["reason"] == "Paddle Sports runs in Summer only."


def test_a_preset_leaves_out_what_does_not_run_on_its_dates():
    """One preset works all year: an activity that runs on none of the group's days is left out with one line
    saying when it runs, never failed ("Couldn't place …")."""
    needs = tuple(C.BOOKING_PRESETS["day-camp-week"]["needs"])
    codes = lambda kept: {code for code, _, _ in kept}  # noqa: E731
    kept, left = availability._in_season(needs, booking.group_days(MON, date(2026, 12, 18), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "SS"}
    assert left == "Left out: Challenge Course runs in Spring, Summer and Fall only. Paddle Sports runs in Summer only."
    kept, left = availability._in_season(needs, booking.group_days(date(2027, 7, 12), date(2027, 7, 16), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "CC", "PS"}
    assert left == "Left out: Snowshoeing runs in Winter only."
    # A week from fall into winter keeps what runs on any of its days.
    kept, left = availability._in_season(needs, booking.group_days(date(2026, 11, 23), date(2026, 11, 27), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "SS", "CC"}
    assert left == "Left out: Paddle Sports runs in Summer only."
    assert availability._in_season(needs, []) == (needs, "")  # no day to judge by


def test_the_draft_board_writes_a_day_as_every_page_does():
    head = availability._day_head(date(2026, 12, 21))
    assert re.sub(r"<[^>]+>", "", head).replace("&nbsp;", " ") == "Mon Dec 21"


def test_bookings_default_preset_works_in_winter(monkeypatch, tmp_path):
    """The sample's dates are winter: Booking opens on Day camp week, which leaves out Challenge Course and Paddle
    Sports in plain words instead of failing them."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    at = run_page(monkeypatch, "availability", role="Program manager")
    assert errors(at) == []
    assert at.selectbox(key="gb_preset").value == "day-camp-week"
    assert not [w.value for w in at.warning if "Challenge Course" in w.value or "Paddle Sports" in w.value]
    assert "Left out: Challenge Course runs in Spring, Summer and Fall only. Paddle Sports runs in Summer only." in \
        [c.value for c in at.caption]
    assert not [m.value for m in [*at.markdown, *at.caption, *at.warning] if "(config)" in m.value]


def test_a_group_schedule_with_nothing_in_season_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "availability")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Program manager"
    at.session_state["gb_preset"] = "day-camp-week"  # picked already, so the table below stays as it is
    at.session_state["gb_needs"] = pd.DataFrame([{"Program": "Paddle Sports (PS)", "How many": 1, "When": "Any time"}])
    at.run()
    assert errors(at) == []
    assert [i.value for i in at.info] == ["Left out: Paddle Sports runs in Summer only. Add a program that runs on "
                                          "these dates, or pick other dates."]
    assert not at.warning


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
