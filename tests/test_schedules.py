"""Ski & Snowboard workbook import, the school district schedule and the calendar list.

Every name here is invented. The workbook is built in memory with openpyxl in
the same layout as the real daily sheets.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from roundup import calendars, rules
from roundup import config as C
from roundup.schema import normalize_events
from roundup.sources import school, ski

openpyxl = pytest.importorskip("openpyxl")

# Participant names that must never survive the import (only initials may).
PARTICIPANTS = ["Jo Smith", "Smith", "Ana Bee", "Cy Dee", "Max Moe", "Roster Person", "Roster Kid",
                "Partner Staffer"]
SUPPORT_WORDS = ["BI SKI", "MONO", " VI", "28082", "12345", "(r)", "(f)"]


def _workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "MON 12-7"
    ws["A1"], ws["B1"] = "MONDAY", datetime(2026, 12, 7)
    ws["B3"] = "Session 1"
    for col, text in zip("ABCDE", ["INSTRUCTOR", "AM", "Volunteer", "PM", "Volunteer"]):
        ws[f"{col}5"] = text
    rows = [
        ["Pat Example (r)", "Jo Smith BI SKI DV (28082) (r)", "Lee Helper 12345", "OFF", ""],
        ["Sam Sample", "Team Flyers AM", "", "SUPERVISOR", ""],
        ["Kim Demo", "Team Flyers AM", "", "Ana Bee & Cy Dee VI", "Vol One + Vol Two"],
        ["", "Max Moe MONO (f)", "", "", ""],
        ["FLEX", "", "", "", ""],
        ["Flex Person", "", "", "", ""],
        ["Flex Busy", "RIT Day 1", "", "", ""],
    ]
    for r, values in enumerate(rows, start=6):
        for col, value in zip("ABCDE", values):
            ws[f"{col}{r}"] = value
    ws["A13"] = "Key:"
    # Side columns hold rosters. Only a list under a program's name is counted; names never survive.
    ws["G6"], ws["G7"] = "Roster Person One", "Roster Person Two"
    ws["G9"], ws["G10"], ws["G11"], ws["G12"] = "Team Flyers AM", "Roster Kid One", "Roster Kid Two", "Roster Kid Three"
    ws["H9"], ws["H10"] = "Team Flyers STAFF", "Partner Staffer"
    return wb


@pytest.fixture(scope="module")
def ski_rows():
    rows = []
    for ws in _workbook().worksheets:
        rows.extend(ski.parse_sheet(ws, mask=True))
    return pd.DataFrame(rows, columns=ski.SNAPSHOT_COLUMNS)


def test_ski_import_keeps_initials_only(ski_rows):
    text = " | ".join(ski_rows.astype(str).agg(" ".join, axis=1))
    for name in PARTICIPANTS:
        assert name not in text, name
    for word in SUPPORT_WORDS:
        assert word not in text, word
    lessons = ski_rows[ski_rows["kind"] == "lesson"]
    assert set(lessons["title"]) == {"Ski lesson · J.S.", "Ski lesson · A.B. & C.D.", "Ski lesson · M.M."}


def test_ski_import_reads_the_grid(ski_rows):
    offsite = ski_rows[ski_rows["title"] == "Ski lesson · J.S."].iloc[0]
    assert offsite["location"] == "Offsite" and "Deer Valley" in offsite["notes"]
    assert offsite["instructor"] == "Pat Example" and offsite["volunteers"] == "Lee Helper"
    pair = ski_rows[ski_rows["title"] == "Ski lesson · A.B. & C.D."].iloc[0]
    assert pair["volunteers"] == "Vol One; Vol Two" and pair["half"] == "PM"
    unstaffed = ski_rows[ski_rows["title"] == "Ski lesson · M.M."].iloc[0]
    assert unstaffed["instructor"] == "" and "NOT STAFFED" in unstaffed["notes"]
    assert ski.PREFERENCE_NOTE in unstaffed["notes"]
    assert ski.REQUESTED_NOTE in offsite["notes"]
    team = ski_rows[(ski_rows["kind"] == "program") & (ski_rows["title"] == "Team Flyers AM")]
    assert set(team["instructor"]) == {"Sam Sample", "Kim Demo"} and set(team["half"]) == {"AM"}
    assert ((ski_rows["kind"] == "off") & (ski_rows["instructor"] == "Pat Example")).sum() == 1
    sup = ski_rows[(ski_rows["kind"] == "shift") & (ski_rows["title"] == "Supervisor")]
    assert list(sup["instructor"]) == ["Sam Sample"]
    flex = ski_rows[ski_rows["instructor"] == "Flex Person"]
    assert list(flex["kind"]) == ["flex"] and list(flex["title"]) == ["Flex (on call)"]  # free, not a shift
    busy = ski_rows[(ski_rows["instructor"] == "Flex Busy") & (ski_rows["kind"] == "flex")]
    assert list(busy["title"]) == ["Flex"]  # flex, but assigned: not on call
    assert set(team["booked"]) == {"3"}  # Team Flyers roster, counted
    assert list(ski_rows.loc[ski_rows["kind"] == "banner", "title"]) == ["Session 1"]


def test_ski_rows_become_events(ski_rows):
    ev = normalize_events(ski.events_from_rows(ski_rows))
    assert set(ev["source"]) == {"ski_schedule"}
    kinds = ev["event_type"].value_counts().to_dict()
    assert kinds["individual lesson"] == 3 and kinds["time off"] == 1 and kinds["staff shift"] == 3
    assert kinds["on call"] == 1 and kinds["flex"] == 1
    on_call = ev[ev["event_type"] == "on call"].iloc[0]
    assert on_call["all_day"] and on_call["title"].startswith("Flex Person") and len(on_call["staff"]) == 1
    assert calendars.home_calendar(on_call.to_dict()) == "staff"
    team = ev[ev["title"] == "Team Flyers AM"].iloc[0]
    assert team["booked"] == 3
    assert rules.check_staff_double_booking(ev) == []
    shift = ev[(ev["event_type"] == "staff shift") & ev["title"].str.contains("supervisor")].iloc[0]
    assert shift["start"].hour == 8 and shift["end"].hour == 15
    attention = rules.needs_attention(ev)
    assert list(attention["reason"]) == ["Lesson with no instructor on the ski schedule"]


def test_school_district_rows():
    df = pd.DataFrame([
        {"date": "2027-01-05", "start": "10:30am", "end": "11:45am", "school": "Maple Elementary (sample)",
         "level": "Elementary", "programs": "NS/SSH", "status": "", "rooms": "", "note": ""},
        {"date": "2027-01-06", "start": "12:15pm", "end": "1:15pm", "school": "Ridge Middle (sample)",
         "level": "Middle", "programs": "TB", "status": "cancelled", "rooms": "", "note": "Make-up next week"},
        {"date": "2027-02-16", "start": "", "end": "", "school": "", "level": "", "programs": "",
         "status": "", "rooms": "MPR 2; MPR 3", "note": "TBD: staging"},
    ])
    ev = normalize_events(school.events_from_rows(df))
    visit, cancelled, closure = ev.iloc[0], ev.iloc[1], ev.iloc[2]
    assert visit["program_code"] == "NS/SS" and visit["tags"] == ["Elementary"]
    assert visit["start"] == pd.Timestamp("2027-01-05 10:30") and visit["event_type"] == "day group"
    assert cancelled["status"] == "cancelled"
    assert closure["event_type"] == "room booking" and closure["all_day"]
    assert closure["title"] == "Unavailable: MPR 2, MPR 3" and closure["notes"] == "TBD: staging"
    assert set(calendars.assign(ev)["cal"]) == {"slcsd"}
    assert rules.check_time_blocks(ev) == []  # visits set their own times


def _one(**kw) -> dict:
    row = {"source": "outlook", "event_type": "day group", "department": "Recreation", "title": "AR - Group",
           "group_name": "", "calendar": "", "vehicles": [], "rooms": [], "staff": []}
    row.update(kw)
    return row


@pytest.mark.parametrize("kw, expected", [
    ({"source": "ski_schedule", "event_type": "individual lesson", "department": "Ski & Snowboard"}, "ski"),
    ({"source": "ski_schedule", "event_type": "time off"}, "staff"),
    ({"source": "school_district"}, "slcsd"),
    ({"title": "IC - Demo School District"}, "slcsd"),
    ({"source": "group_estimates"}, "estimates"),
    ({"source": "lodge", "event_type": "lodge stay"}, "lodge"),
    ({"event_type": "vehicle", "department": "Equipment"}, "vehicles"),
    ({"event_type": "MOD"}, "staff"),
    ({"event_type": "staff shift", "calendar": "Intern Schedule"}, "interns"),
    ({"department": "Camps/Community/Education", "event_type": "camp"}, "camps"),
    ({"department": "Camps/Community/Education", "title": "Holiday Movie Night"}, "community"),
    ({"department": "Adventure"}, "adventure"),
    ({"department": "Equestrian"}, "equestrian"),
    ({"department": "Nobody knows"}, "other"),
])
def test_home_calendar(kw, expected):
    assert calendars.home_calendar(_one(**kw)) == expected


def test_events_also_show_on_resource_calendars():
    ev = _one(vehicles=["B05"], rooms=["Lodge Room 101"], staff=["vol-1", "inst-1"])
    assert calendars.all_calendars(ev, "rec", {"vol-1"}) == ["rec", "vehicles", "lodge", "volunteers"]
    frame = pd.DataFrame([{**ev, "cals": ["rec", "vehicles"]}, {**_one(), "cals": ["adventure"]}])
    assert len(calendars.visible(frame, {"vehicles"})) == 1


def test_every_calendar_is_complete():
    from roundup.views.programs import VIEWS
    for key, cal in C.CALENDARS.items():
        assert cal["label"] and cal["group"] and cal["family"] in C.CALENDAR_FAMILIES, key
        assert cal.get("view", "week") in VIEWS, key
    assert set(C.DEPARTMENT_CALENDARS.values()) <= set(C.CALENDARS)
    # Estimates (not bookings) and people's duty/time off start switched off.
    assert calendars.default_visible() == set(C.CALENDARS) - {"estimates", "staff"}


# ---------------------------------------------------------------------------
# The day the app opens on
# ---------------------------------------------------------------------------

def _two_events() -> pd.DataFrame:
    """One booking inside the snapshot window and one months ahead (invented)."""
    return pd.DataFrame({"start": [datetime(2031, 3, 3, 9), datetime(2031, 9, 1, 9)],
                         "end": [datetime(2031, 3, 3, 12), datetime(2031, 9, 1, 12)]})


def test_starting_day_is_today_inside_the_window(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_today", lambda: date(2031, 3, 10))
    assert data.app_today(_two_events(), "real", ("2031-02-24", "2031-03-31")) == date(2031, 3, 10)


def test_starting_day_ignores_far_ahead_bookings_once_the_window_has_passed(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_today", lambda: date(2031, 5, 1))
    assert data.app_today(_two_events(), "real", ("2031-02-24", "2031-03-31")) == date(2031, 3, 31)
    monkeypatch.setattr(C, "SAMPLE_ANCHOR_DATE", date(2031, 3, 3))
    assert data.app_today(_two_events(), "sample", ("2031-02-24", "2031-03-31")) == date(2031, 3, 3)


def test_starting_day_without_a_window_goes_by_the_events(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_today", lambda: date(2031, 5, 1))
    assert data.app_today(_two_events(), "real") == date(2031, 5, 1)
    assert data.app_today(_two_events(), "real", ("", "")) == date(2031, 5, 1)
