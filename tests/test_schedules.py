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


def test_ski_rows_carry_the_new_columns_and_read_the_old_layout_as_before(ski_rows):
    """Wave 4's columns come after W3's ten (roundup/skischema.SHEET_COLUMNS), and a sheet with no sections, fills
    or cancelled block reads as it did (tests/test_ski_sources.py has the sheet with them)."""
    assert list(ski_rows.columns) == ski.SNAPSHOT_COLUMNS
    assert ski.SNAPSHOT_COLUMNS[:10] == ["date", "half", "kind", "title", "instructor", "volunteers", "location",
                                         "status", "notes", "booked"]
    assert set(ski_rows["tab"]) == {"MON 12-7"}
    assert set(ski_rows["section"]) == set(ski_rows["fill"]) == set(ski_rows["below_grid"]) == {""}
    assert set(ski_rows["pkey"]) == set(ski_rows["discipline"]) == {""}  # matching and disciplines are off
    lessons = ski_rows[ski_rows["kind"] == "lesson"].set_index("initials")
    assert sorted(lessons.index) == ["A.B. & C.D.", "J.S.", "M.M."]
    assert (lessons.loc["J.S.", "resort"], lessons.loc["J.S.", "hoc"]) == ("DV", "1")
    assert (lessons.loc["M.M.", "resort"], lessons.loc["M.M.", "hoc"]) == ("", "")
    assert list(lessons.loc[["J.S.", "M.M.", "A.B. & C.D."], "lesson_type"]) == ["Equipment", "Equipment", "Ski"]
    assert set(ski_rows.loc[ski_rows["kind"] != "lesson", "initials"]) == {""}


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
    assert closure["event_type"] == "closure" and closure["all_day"]  # closed is closed: never a room booking
    assert closure["title"] == "Unavailable: MPR2, MPR3" and closure["notes"] == "TBD: staging"
    assert closure["rooms"] == ["MPR2", "MPR3"]  # one name per room, however it was written
    assert school.events_from_rows(df.assign(rooms="Multi-Purpose Room 2"))["rooms"].iloc[2] == ["MPR2"]
    assert set(calendars.assign(ev)["cal"]) == {"slcsd"}
    assert rules.check_time_blocks(ev) == []  # visits set their own times


def _visit(day: str, school_name: str, programs: str = "IC/TB", start: str = "10:30am") -> dict:
    return {"date": day, "start": start, "end": "11:45am", "school": school_name, "level": "Elementary",
            "programs": programs, "status": "", "rooms": "", "note": ""}


def test_school_ids_do_not_depend_on_other_rows():
    """A visit's id comes from what it is, never from where its row sits: a row added above it, as the sample
    world's file gets when its weeks move on, never moves a plan to a different visit."""
    rows = [_visit("2027-01-05", "Maple Elementary (sample)"), _visit("2027-01-06", "Ridge Middle (sample)", "TB"),
            _visit("2027-01-07", "Valley High (sample)")]

    def ids(given: list[dict]) -> pd.DataFrame:
        return school.events_from_rows(pd.DataFrame(given))[["event_id", "source_id"]]

    before = ids(rows)
    after = ids([_visit("2027-01-04", "Juniper Elementary (sample)", "SSH")] + rows)
    assert list(after["event_id"].iloc[1:]) == list(before["event_id"])
    assert list(after["source_id"]) == [f"{C.SCHOOL_DISTRICT_FILE} row {n}" for n in (2, 3, 4, 5)]  # a person's row
    # Two rows just alike are two visits, the first keeping the id it had alone.
    twice = ids([rows[0], rows[0]])["event_id"]
    assert twice.is_unique and twice.iloc[0] == before["event_id"].iloc[0]


def test_ski_lesson_ids_do_not_depend_on_other_lessons(ski_rows):
    """A lesson added to the day's sheet never gives another lesson's plans to it: an id counts only the same
    lessons above it that day (same half, instructor and title)."""
    def lesson_ids(rows: pd.DataFrame) -> dict:
        ev = ski.events_from_rows(rows)
        ev = ev[ev["event_type"] == "individual lesson"]
        return dict(zip(ev["title"], ev["event_id"]))

    before = lesson_ids(ski_rows)
    first = ski_rows.index[ski_rows["kind"] == "lesson"][0]
    added = ski_rows.loc[[first]].assign(title="Ski lesson · Z.Z.", instructor="Kim Demo", half="AM")
    after = lesson_ids(pd.concat([added, ski_rows], ignore_index=True))
    assert len(after) == len(before) + 1 and {t: after[t] for t in before} == before
    again = pd.concat([ski_rows, ski_rows.loc[[first]]], ignore_index=True)
    ev = ski.events_from_rows(again)
    # The event's title says the row's section-level type (ski.lesson_title); its id is made from the row's title.
    shown = ski.lesson_title(ski_rows.loc[first, "title"], ski_rows.loc[first, "lesson_type"])
    twins = ev.loc[ev["title"] == shown, "event_id"]
    assert len(twins) == 2 and twins.is_unique and twins.iloc[0] == before[shown]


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
    ({"event_type": "staff shift", "calendar": "COACH Interns"}, "interns"),
    ({"event_type": "staff shift", "calendar": "Custom Schedule"}, "rec"),
    ({"event_type": "training", "department": "Volunteers", "calendar": "NAC Volunteer"}, "volunteers"),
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


def test_copies_on_volunteer_and_intern_calendars_show_there_too():
    ev = _one(department="Adventure", calendar="Adventure Schedule + NAC Volunteer")
    assert calendars.all_calendars(ev, "adventure", set()) == ["adventure", "volunteers"]
    ev = _one(department="Camps/Community/Education", event_type="camp", calendar="Camps + COACH Interns")
    assert calendars.all_calendars(ev, "camps", set()) == ["camps", "interns"]
    # Only a calendar's whole label counts, not a title that happens to contain it.
    assert calendars.all_calendars(_one(calendar="Old NAC Volunteer list"), "rec", set()) == ["rec"]


def test_intern_role_comes_from_intern_schedule_shifts_only():
    from roundup import data
    raw = pd.DataFrame([
        # On COACH the people invited are coordinators; the interns are named in the subject.
        _one(event_type="staff shift", calendar="COACH Interns", staff=["coach-1"],
             department="Camps/Community/Education"),
        _one(event_type="staff shift", calendar="Intern Schedule + Custom Schedule", staff=["intern-1"]),
        _one(event_type="staff shift", calendar="Custom Schedule", staff=["gf-1"])])
    roles = data.build_staff(raw).set_index("staff_id")["role"]
    assert roles["intern-1"] == "intern" and roles["coach-1"] != "intern" and roles["gf-1"] != "intern"
    # Both still land on Interns.
    assert [calendars.home_calendar(ev) for ev in raw.to_dict("records")] == ["interns", "interns", "rec"]


def test_sample_volunteer_and_coach_calendars(sample_snapshot):
    ev, staff = sample_snapshot.events, sample_snapshot.staff
    # Copies merge into the program's own event, which also shows on Volunteers / Interns.
    vol = ev[ev["calendar"].str.contains("NAC Volunteer", regex=False)]
    copies = vol[vol["calendar"] != "NAC Volunteer"]
    assert len(copies) == 1 and copies.iloc[0]["calendar"] == "Adventure Schedule + NAC Volunteer"
    assert copies.iloc[0]["cal"] == "rec" and "volunteers" in copies.iloc[0]["cals"]
    assert set(vol.loc[vol["calendar"] == "NAC Volunteer", "cal"]) == {"volunteers"}
    camp = ev[ev["calendar"] == "Camps + COACH Interns"]
    assert len(camp) == 1 and camp.iloc[0]["cal"] == "camps" and "interns" in camp.iloc[0]["cals"]
    # COACH shifts land on Interns; the coordinator on them keeps their own role and department.
    shifts = ev[ev["calendar"] == "COACH Interns"]
    assert len(shifts) and set(shifts["cal"]) == {"interns"}
    coach = staff[staff["staff_id"].isin({s for ids in shifts["staff"] for s in ids})]
    assert list(coach["role"]) != ["intern"] and list(coach["department"]) == ["Camps/Community/Education"]


def test_sample_equestrian_calendar(sample_snapshot):
    ev = sample_snapshot.events
    eq = ev[ev["calendar"].str.contains("NAC Equestrian", regex=False)]
    # The EAL copy merges into the program's own event, and that event into the session sheet's line
    # for the same group (eqsync); the team meeting and a visit are the calendar's own.
    copies = eq[eq["calendar"] != "NAC Equestrian"]
    assert len(copies) == 1
    assert copies.iloc[0]["calendar"] == "Equestrian session sheet + Adventure Schedule + NAC Equestrian"
    assert copies.iloc[0]["source"] == "equestrian_schedule" and copies.iloc[0]["cal"] == "equestrian"
    assert "Outlook has: 1:00 PM–2:15 PM" in copies.iloc[0]["notes"]  # the sheet starts it at 1:15
    own = eq[eq["calendar"] == "NAC Equestrian"]
    assert set(own["title"]) == {"Barn Team Huddle", "Sample Youth League barn visit"}
    assert set(own["cal"]) == {"equestrian"}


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
    # Real data opens on today in Utah even past where its copy stops (owner, Dec 26, 2026: never a day gone by).
    assert data.app_today(_two_events(), "real", ("2031-02-24", "2031-03-31")) == date(2031, 5, 1)
    monkeypatch.setattr(C, "SAMPLE_ANCHOR_DATE", date(2031, 3, 3))
    assert data.app_today(_two_events(), "sample", ("2031-02-24", "2031-03-31")) == date(2031, 3, 3)


def test_starting_day_without_a_window_goes_by_the_events(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_today", lambda: date(2031, 5, 1))
    assert data.app_today(_two_events(), "real") == date(2031, 5, 1)
    assert data.app_today(_two_events(), "real", ("", "")) == date(2031, 5, 1)
