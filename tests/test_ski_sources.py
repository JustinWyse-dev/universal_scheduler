"""Ski sources: the ski sheet's new columns, participant keys, the lesson coverage sheet's time off, the Snapshot's
ski fields, their "as of" and the imports (roundup/sources/ski.py, skikey.py, data.py, import_schedule.py).

Every name here is invented. Workbooks are built in memory with openpyxl (*.xlsx is git-ignored) and every file is
written to pytest's own temporary folder, never data/raw/.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import types
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, import_schedule, rules, skikey, skischema
from roundup.salesforce import records, sample as sf_sample, ski_bookings
from roundup.schema import normalize_events
from roundup.sources import ski
from roundup.sources.common import staff_id_for

from .conftest import person, staff_df

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.styles import PatternFill  # noqa: E402

# Invented participants: never kept, printed or logged whole (initials only).
PARTICIPANTS = ["Tove Alder", "Pell Birch", "Quin Cedar", "Rue Dove", "Sol Elm", "Uma Fern", "Ida Grove",
                "Kai Heath"]
NEVER = [*PARTICIPANTS, "Tove", "Alder", "Pell", "Birch", "Cedar", "Grove", "Heath", "28082", "12345"]
FILLS = {"no_instructor": "FFFF0000", "needs_volunteer": "FFFFFF00", "offered": "FFF4CCCC", "session": "FFCFE2F3",
         "other": "FF123456"}
SECRET = "an-invented-test-secret"


def _fill(cell, kind: str) -> None:
    argb = FILLS[kind]
    cell.fill = PatternFill(fill_type="solid", start_color=argb, end_color=argb)


def _workbook():
    """One day's tab: every section and fill, start times over a group and in a cell, a resort by code and by name,
    an appointment number, a lesson with no instructor, FLEX, and two lines under a cancelled heading (one with no
    instructor)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "MON 12-7"
    ws["A1"], ws["B1"] = "MONDAY", datetime(2026, 12, 7)
    for col, text in zip("ABCDE", ["INSTRUCTOR", "AM", "Volunteer", "PM", "Volunteer"]):
        ws[f"{col}3"] = text
    rows = [
        ["EQUIPMENT", time(9, 30), "", "1:00 PM", ""],                          # 4: a section with its start times
        ["Wren Sample", "Tove Alder BI SKI DV (28082)", "", "OFF", ""],          # 5
        ["Ash Sample", "Pell Birch mono", "Vol Sample", "Pell Birch mono", ""],  # 6: one person AM and PM
        ["Priority Booking", "", "", "", ""],                                    # 7
        ["Lark Sample", "Quin Cedar 10:00 AM CY", "", "Rue Dove SB", ""],        # 8
        ["Single:", "", "", "", ""],                                             # 9
        ["9:00 - 11:30", "", "", "", ""],                                        # 10: a start-time heading
        ["", "Sol Elm", "", "", ""],                                             # 11: no instructor yet
        ["SESSION", "", "", "", ""],                                             # 12
        ["Vale Sample", "Session 2 - Uma Fern VI", "", "", ""],                  # 13: a program naming one person
        ["FLEX", "", "", "", ""],                                                # 14
        ["Flex Sample", "", "", "", ""],                                         # 15
        ["Cancelled (2)", "", "", "", ""],                                       # 16: the grid ends here
        ["", "Ida Grove (12345)", "", "", ""],                                   # 17: cancelled, no instructor
        ["Wren Sample", "", "", "Kai Heath Park City Mountain", ""],             # 18: cancelled, with one
        ["Key:", "", "", "", ""],                                                # 19
    ]
    for r, values in enumerate(rows, start=4):
        for col, value in zip("ABCDE", values):
            if value != "":
                ws[f"{col}{r}"] = value
    _fill(ws["B5"], "no_instructor")
    _fill(ws["B6"], "needs_volunteer")
    _fill(ws["B8"], "offered")
    _fill(ws["D8"], "other")
    _fill(ws["B13"], "session")
    _fill(ws["B17"], "offered")
    return wb


def _rows(disciplines: bool | None = None) -> pd.DataFrame:
    return pd.DataFrame(ski.parse_sheet(_workbook().active, disciplines=disciplines), columns=ski.SNAPSHOT_COLUMNS)


def _row(rows: pd.DataFrame, initials: str, half: str = "AM") -> pd.Series:
    [hit] = rows.index[(rows["initials"] == initials) & (rows["half"] == half)]
    return rows.loc[hit]


@pytest.fixture
def matching_on(monkeypatch):
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    monkeypatch.setenv(skikey.SECRET, SECRET)


# ---------------------------------------------------------------------------
# The sheet's new columns
# ---------------------------------------------------------------------------
def test_the_sheet_columns_are_skischemas():
    assert ski.SNAPSHOT_COLUMNS == list(skischema.SHEET_COLUMNS)
    assert ski.SNAPSHOT_COLUMNS[:10] == ["date", "half", "kind", "title", "instructor", "volunteers", "location",
                                         "status", "notes", "booked"]


def test_each_lesson_gets_its_section_start_fill_resort_and_type():
    rows = _rows()
    want = {  # (initials, half): section, start, fill, resort, hoc, lesson_type, below_grid
        ("T.A.", "AM"): ("Equipment", "09:30", "no_instructor", "DV", "1", "Equipment", ""),
        ("P.B.", "AM"): ("Equipment", "09:30", "needs_volunteer", "", "", "Equipment", ""),
        ("P.B.", "PM"): ("Equipment", "13:00", "", "", "", "Equipment", ""),
        ("Q.C.", "AM"): ("Priority Booking", "10:00", "offered", "CY", "", "Ski", ""),
        ("R.D.", "PM"): ("Priority Booking", "", "other", "", "", "Snowboard", ""),
        ("S.E.", "AM"): ("Single", "09:00", "", "", "", "Ski", ""),
        ("U.F.", "AM"): ("Session", "", "session", "", "", "Session", ""),
        ("I.G.", "AM"): ("", "", "offered", "", "1", "Ski", "1"),
        ("K.H.", "PM"): ("", "", "", "PCM", "", "Ski", "1"),
    }
    for (initials, half), expected in want.items():
        row = _row(rows, initials, half)
        got = tuple(row[c] for c in ("section", "start", "fill", "resort", "hoc", "lesson_type", "below_grid"))
        assert got == expected, (initials, half, got)
        assert row["tab"] == "MON 12-7" and row["pkey"] == "" and row["discipline"] == ""  # matching and disciplines off
    assert len(rows[rows["initials"] != ""]) == len(want)
    session = _row(rows, "U.F.")
    assert session["kind"] == "program" and session["title"] == "Session 2 · U.F."  # a session lesson for one person
    # Lines that aren't lessons carry no lesson columns.
    others = rows[~rows["kind"].isin(["lesson", "program"])]
    assert set(others["section"]) == {""} and set(others["lesson_type"]) == {""} and set(others["below_grid"]) == {""}
    assert set(others["tab"]) == {"MON 12-7"}


def test_lines_under_the_grid_are_cancelled_never_a_lesson_that_needs_an_instructor():
    rows = _rows()
    below = rows[rows["below_grid"] == "1"]
    assert sorted(below["initials"]) == ["I.G.", "K.H."]
    assert set(below["status"]) == {"cancelled"} and set(below["kind"]) == {"lesson"}
    assert not below["notes"].str.contains("NOT STAFFED").any()
    assert list(rows.loc[rows["notes"].str.contains("NOT STAFFED"), "initials"]) == ["S.E."]
    # Wren Sample, under the grid with a cancelled lesson, works no extra shift and isn't OFF twice.
    wren = rows[rows["instructor"] == "Wren Sample"]
    assert sorted(wren["kind"]) == ["lesson", "lesson", "off", "shift"]
    # The events: nothing under the grid makes one, and only the lesson on the grid with no instructor needs one.
    events, ids = ski.events_from_rows(rows, row_ids=True)
    assert [ids[i] for i in below.index] == ["", ""]
    ev = normalize_events(events)
    assert list(rules.needs_attention(ev)["reason"]) == ["Lesson with no instructor on the ski schedule"]
    assert len(ev[ev["event_type"] == "individual lesson"]) == 6
    assert not ev["title"].str.contains("I.G.|K.H.", regex=False).any()


def test_the_flex_and_shift_lines_are_read_as_before():
    rows = _rows()
    flex = rows[rows["instructor"] == "Flex Sample"]
    assert list(flex["kind"]) == ["flex"] and list(flex["title"]) == ["Flex (on call)"]
    assert set(rows.loc[rows["kind"] == "shift", "instructor"]) == {"Wren Sample", "Ash Sample", "Lark Sample",
                                                                    "Vale Sample"}
    assert list(rows.loc[rows["kind"] == "off", "instructor"]) == ["Wren Sample"]


def test_no_name_and_no_appointment_number_survive_the_import():
    rows = _rows(disciplines=True)
    text = rows.to_csv(index=False)
    assert [w for w in NEVER if w in text] == []
    # Disciplines only as generic terms, and only when they're kept.
    disc = {(r["initials"], r["half"]): r["discipline"] for _, r in rows.iterrows() if r["discipline"]}
    assert disc == {("T.A.", "AM"): "bi-ski", ("P.B.", "AM"): "mono-ski", ("P.B.", "PM"): "mono-ski",
                    ("R.D.", "PM"): "snowboard", ("U.F.", "AM"): "VI"}
    assert set(_rows()["discipline"]) == {""}  # the switch is off by default


def test_a_fill_is_named_by_its_color_whatever_its_alpha():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"].fill = PatternFill(fill_type="solid", start_color="00FF0000", end_color="00FF0000")
    ws["A2"].fill = PatternFill(fill_type="solid", start_color="FFFFFFFF", end_color="FFFFFFFF")
    assert ski.fill_of(ws["A1"]) == "no_instructor"
    assert ski.fill_of(ws["A2"]) == "" and ski.fill_of(ws["A3"]) == ""


@pytest.mark.parametrize("text, heading", [
    ("CANCELLED", True), ("Cancelled:", True), ("Cancellations (3)", True), ("Cancelled 12/7", True),
    ("CXL", True), ("cxl Jo Sample", False), ("Cancelled Sample", False), ("Pat Example", False)])
def test_the_cancelled_heading(text, heading):
    assert ski.below_heading(text) is heading


@pytest.mark.parametrize("value, clock", [
    ("9:30", "09:30"), ("9:30 AM", "09:30"), ("1:00", "13:00"), ("1:00 pm", "13:00"), ("10am", "10:00"),
    (time(13, 15), "13:15"), (datetime(1899, 12, 30, 9, 0), "09:00"), ("9:00 - 11:30", "09:00"),
    ("9:00 to 11:30", "09:00"), ("Session 2 PM", ""), ("28082", ""), (datetime(2026, 12, 7), "")])
def test_start_times(value, clock):
    assert ski.clock_of(value) == clock


def test_an_old_ski_csv_still_loads(tmp_path):
    """A file imported before these columns existed: every new column reads "", and its events are what they were."""
    rows = _rows()
    old = rows.loc[rows["below_grid"] == "", ski.SNAPSHOT_COLUMNS[:10]]
    old.to_csv(tmp_path / C.SKI_SCHEDULE_FILE, index=False)
    read = ski.read_rows(tmp_path)
    assert list(read.columns) == ski.SNAPSHOT_COLUMNS and set(read["pkey"]) == {""} and len(read) == len(old)
    events, with_ids = ski.load(tmp_path, rows=True)
    before = ski.events_from_rows(pd.read_csv(tmp_path / C.SKI_SCHEDULE_FILE, dtype=str, keep_default_na=False))
    assert list(events["event_id"]) == list(before["event_id"]) == list(ski.events_from_rows(rows)["event_id"])
    assert list(with_ids.columns) == [*ski.SNAPSHOT_COLUMNS, "event_id"]
    assert set(with_ids["event_id"]) == set(events["event_id"])
    assert ski.load(tmp_path / "nothing", rows=True)[1].columns.tolist() == [*ski.SNAPSHOT_COLUMNS, "event_id"]


def test_each_row_carries_the_id_of_the_event_it_made():
    rows = _rows()
    events, ids = ski.events_from_rows(rows, row_ids=True)
    assert len(ids) == len(rows)
    assert list(ski.events_from_rows(rows)["event_id"]) == list(events["event_id"])  # the ids are unchanged
    by_id = events.set_index("event_id")
    kinds = {"lesson": "individual lesson", "shift": "staff shift", "off": "time off", "flex": "on call",
             "program": "session"}
    for i, row in rows.iterrows():
        if row["below_grid"] == "1":
            assert ids[i] == ""
            continue
        assert by_id.loc[ids[i], "event_type"] == kinds[row["kind"]], row["kind"]


def test_each_lessons_event_starts_at_its_rows_start_and_says_its_type():
    """The sheet's time everywhere (owner, Dec 23, 2026): a lesson's event starts at its row's own start (a time in
    its cell or over its group), else at its half day's, and its title's kind is its section-level type. The row
    keeps its own title (the event id and the check-in key are made from it)."""
    rows = _rows()
    events, ids = ski.events_from_rows(rows, row_ids=True)
    by_id = events.set_index("event_id")
    want = {("T.A.", "AM"): ("09:30", "Equipment lesson · T.A.", "Ski lesson · T.A."),
            ("P.B.", "PM"): ("13:00", "Equipment lesson · P.B.", "Ski lesson · P.B."),
            ("Q.C.", "AM"): ("10:00", "Ski lesson · Q.C.", "Ski lesson · Q.C."),
            ("R.D.", "PM"): (C.SKI_HALF_DAYS["PM"][0].strftime("%H:%M"), "Snowboard lesson · R.D.",
                             "Snowboard lesson · R.D."),
            ("S.E.", "AM"): ("09:00", "Ski lesson · S.E.", "Ski lesson · S.E.")}
    for (initials, half), (start, title, row_title) in want.items():
        [i] = rows.index[(rows["initials"] == initials) & (rows["half"] == half) & (rows["below_grid"] != "1")]
        lesson = by_id.loc[ids[i]]
        assert lesson["start"].strftime("%H:%M") == start, initials
        assert lesson["end"].time() == C.SKI_HALF_DAYS[half][1], initials
        assert (lesson["title"], rows.loc[i, "title"]) == (title, row_title), initials


def test_lesson_title_says_the_type_and_leaves_anything_else_alone():
    assert ski.lesson_title("Ski lesson · N.H.", "Equipment") == "Equipment lesson · N.H."
    assert ski.lesson_title("Session lesson · A.W. & B.X.", "Session") == "Session lesson · A.W. & B.X."
    assert ski.lesson_title("Ski lesson", "Snowboard") == "Snowboard lesson"
    assert ski.lesson_title("Ski lesson · N.H.", "") == "Ski lesson · N.H."
    assert ski.lesson_title("Team Flyers AM", "Ski") == "Team Flyers AM"


# ---------------------------------------------------------------------------
# Participant keys (roundup/skikey.py)
# ---------------------------------------------------------------------------
def test_no_key_is_made_while_matching_is_off_or_without_the_secret(monkeypatch):
    monkeypatch.setenv(skikey.SECRET, SECRET)
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", False)
    assert skikey.key("Tove Alder") == "" and not skikey.enabled()
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    assert re.fullmatch(r"[0-9a-f]{16}", skikey.key("Tove Alder")) and skikey.enabled()
    monkeypatch.delenv(skikey.SECRET)
    assert skikey.key("Tove Alder") == "" and not skikey.enabled()
    monkeypatch.setenv(skikey.SECRET, SECRET)
    assert skikey.key("") == "" and skikey.key("  ") == "" and skikey.combined([]) == ""


@pytest.mark.parametrize("a, b, same", [
    ("Tove Alder", "Tove Alder", True),            # exact
    ("tove ALDER", "Tove Alder", True),            # case
    ("Mary-Jo Birch", "Mary Jo Birch", True),      # hyphen
    ("Lou O'Hara", "Lou O’Hara", True),            # apostrophes, straight and curly
    ("José Núñez", "Jose Nunez", True),            # accent
    ("  Tove   Alder ", "Tove Alder", True),       # spaces
    ("Tove Alder", "Tova Alder", False),           # a near match: same initials, another person
])
def test_keys_match_the_same_name_written_differently(matching_on, a, b, same):
    assert (skikey.key(a) == skikey.key(b)) is same


def test_a_near_match_shares_initials_but_never_a_key(matching_on):
    assert skikey.initials("Tove Alder") == skikey.initials("Tova Alder") == "T.A."
    assert skikey.key("Tove Alder") != skikey.key("Tova Alder")


def test_two_people_with_one_name_share_a_key_and_a_key_needs_the_secret(matching_on, monkeypatch):
    """Two people named alike can't be told apart by a key: the Audit pairs on the day and half too."""
    first = skikey.key("Tove Alder")
    assert skikey.key("Tove Alder") == first and re.fullmatch(r"[0-9a-f]{16}", first)
    monkeypatch.setenv(skikey.SECRET, "another-invented-secret")
    assert skikey.key("Tove Alder") != first  # a key means nothing without the host's secret


def test_one_person_am_and_pm_has_one_key_and_two_lessons(matching_on):
    rows = _rows()
    am, pm = _row(rows, "P.B.", "AM"), _row(rows, "P.B.", "PM")
    assert am["pkey"] == pm["pkey"] == skikey.key("Pell Birch") != ""
    assert _row(rows, "T.A.")["pkey"] == skikey.key("Tove Alder") != am["pkey"]
    # A program cell naming one person is keyed too; the cancelled lines keep theirs (so the Audit can say so).
    assert _row(rows, "U.F.")["pkey"] == skikey.key("Uma Fern")
    assert _row(rows, "I.G.")["pkey"] == skikey.key("Ida Grove")
    assert set(rows.loc[rows["initials"] == "", "pkey"]) == {""}


def _two_in_one_cell():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "TUESDAY", datetime(2026, 12, 8)
    for col, text in zip("ABCDE", ["INSTRUCTOR", "AM", "Volunteer", "PM", "Volunteer"]):
        ws[f"{col}2"] = text
    ws["A3"], ws["B3"] = "Lark Sample", "Rue Dove & Quin Cedar"
    return wb


def test_a_cell_for_two_people_is_keyed_by_both_whatever_their_order(matching_on):
    rows = pd.DataFrame(ski.parse_sheet(_two_in_one_cell().active), columns=ski.SNAPSHOT_COLUMNS)
    [lesson] = rows[rows["kind"] == "lesson"].to_dict("records")
    assert lesson["initials"] == "R.D. & Q.C."
    assert lesson["pkey"] == skikey.combined(["Quin Cedar", "Rue Dove"]) == skikey.join_keys(
        [skikey.key("Rue Dove"), skikey.key("Quin Cedar")])
    assert lesson["pkey"].count("+") == 1
    assert skikey.join_keys([skikey.key("Rue Dove"), ""]) == ""  # one without a key: no key at all


# ---------------------------------------------------------------------------
# Lesson coverage: an approved request with no sub is time off
# ---------------------------------------------------------------------------
def _coverage(*rows: dict) -> pd.DataFrame:
    base = dict.fromkeys(skischema.COVERAGE_COLUMNS, "")
    return pd.DataFrame([{**base, "state": "approved", **r} for r in rows], columns=list(skischema.COVERAGE_COLUMNS))


def test_an_approved_request_with_no_sub_is_time_off_and_nothing_else_is():
    wren, ash = staff_id_for("Wren Sample"), staff_id_for("Ash Sample")
    staff = staff_df(person(wren, name="Wren Sample", department="Ski & Snowboard"),
                     person(ash, name="Ash Sample", department="Ski & Snowboard"))
    events = ski.events_from_rows(_rows())  # Wren Sample is OFF on Mon Dec 7 PM on the sheet
    cover = _coverage(
        {"request_id": "r1", "staff_id": ash, "day": "2026-12-08", "half": ""},           # a whole day: one event
        {"request_id": "r2", "staff_id": ash, "day": "2026-12-09", "half": "PM"},         # half a day: one event
        {"request_id": "r3", "staff_id": wren, "day": "2026-12-07", "half": "PM"},        # OFF on the sheet already
        {"request_id": "r4", "staff_id": ash, "day": "2026-12-10", "sub_staff_id": wren},  # a sub: nothing
        {"request_id": "r5", "staff_id": ash, "day": "2026-12-11", "state": "pending"},
        {"request_id": "r6", "staff_id": ash, "day": "2026-12-12", "state": "open"},
        {"request_id": "r7", "staff_id": "someone-not-on-the-list", "day": "2026-12-08"})
    out = data._coverage_time_off(cover, staff, events)
    added = normalize_events(out[out["source"] == data.COVERAGE_SOURCE])
    assert len(out) == len(events) + 2 and len(added) == 2
    day, half = added.iloc[0], added.iloc[1]
    assert day["staff"] == [ash] and day["all_day"] and day["start"] == pd.Timestamp("2026-12-08")
    assert half["start"] == pd.Timestamp("2026-12-09 12:00") and half["end"] == pd.Timestamp("2026-12-09 15:30")
    assert set(added["title"]) == {"Time off"} and set(added["event_type"]) == {"time off"}
    assert set(added["notes"]) == {data.COVERAGE_NOTE}  # where it was approved, never why
    assert added["event_id"].is_unique
    # A whole day for Wren Sample on Dec 7, OFF on the sheet that afternoon: only the morning is added.
    more = data._coverage_time_off(_coverage({"request_id": "r8", "staff_id": wren, "day": "2026-12-07"}),
                                   staff, events)
    [morning] = more[more["source"] == data.COVERAGE_SOURCE].to_dict("records")
    assert (morning["start"], morning["end"]) == ski.shift_window(date(2026, 12, 7), "AM")
    assert data._coverage_time_off(cover.iloc[0:0], staff, events) is events


# ---------------------------------------------------------------------------
# The Snapshot's ski fields, from a copy of the sample with invented ski files beside it
# ---------------------------------------------------------------------------
def _ski_booking_fixture(folder) -> None:
    rows = [{"booking_key": "skb-1", "date": "2026-12-09", "half": "AM", "start": "09:30", "section": "Single",
             "status": "Registered", "initials": "T.A.", "pkey": "s-0001"},
            {"booking_key": "skb-2", "date": "2026-12-16", "half": "PM", "status": "Waitlist", "group": "1",
             "participants": "0"}]
    recs = [records.make_record("Sample_Ski_Booking__c", sf_sample._sf_id("a7Q", i),
                                {c: r.get(c, "") for c in skischema.BOOKING_COLUMNS if c != "record_id"})
            for i, r in enumerate(rows, start=1)]
    body = records.query_response(recs, "2026-12-07T07:00:00")
    body["fields"] = ["start", "participants"]
    (folder / "salesforce" / ski_bookings.FIXTURE).write_text(json.dumps(body), encoding="utf-8")


@pytest.fixture(scope="module")
def ski_snapshot(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ski") / "sample"
    shutil.copytree(C.SAMPLE_DIR, folder)
    sheet = pd.read_csv(folder / C.SKI_SCHEDULE_FILE, dtype=str, keep_default_na=False)
    lessons = sheet[(sheet["kind"] == "lesson") & (sheet["instructor"] != "") & (sheet["date"] == "2026-12-09")
                    & (sheet["half"] == "AM")]
    who = staff_id_for(lessons["instructor"].iloc[0])
    off = sheet[sheet["kind"] == "off"].iloc[0]
    pd.DataFrame([{"staff_id": who, "checkoff": "Bi-ski", "new_hire": ""},
                  {"staff_id": who, "checkoff": "Mono-ski", "new_hire": "1"}]) \
        .to_csv(folder / C.SKI_CHECKOFFS_FILE, index=False)
    _coverage({"request_id": "c1", "staff_id": who, "day": "2026-12-09", "half": "AM", "requested_on": "2026-11-20"},
              {"request_id": "c2", "staff_id": staff_id_for(off["instructor"]), "day": off["date"],
               "half": off["half"], "requested_on": "2026-11-20"},
              {"request_id": "c3", "staff_id": who, "day": "2026-12-10", "sub_staff_id": "x",
               "requested_on": "2026-11-20"},
              {"request_id": "c4", "staff_id": who, "day": "2026-12-11", "state": "open",
               "requested_on": "2026-12-01"}).to_csv(folder / C.SKI_COVERAGE_FILE, index=False)
    _ski_booking_fixture(folder)
    return data.load_snapshot("sample", folder=folder), who


def test_the_snapshot_holds_the_ski_rows_with_their_event_ids(ski_snapshot):
    snap, _ = ski_snapshot
    rows = snap.ski_rows
    assert list(rows.columns) == [*skischema.SHEET_COLUMNS, "event_id"] and len(rows)
    assert set(rows["event_id"]) - {""} <= set(snap.events["event_id"])
    # Every lesson on a day's grid made an event; a line below the grid (the sheet's record of a cancellation, which
    # the sample has on a few days) makes none.
    below = rows["below_grid"] == "1"
    assert (rows.loc[(rows["kind"] == "lesson") & ~below, "event_id"] != "").all()
    assert below.any() and (rows.loc[below, "event_id"] == "").all()


def test_the_snapshot_holds_check_offs_coverage_and_ski_bookings(ski_snapshot):
    snap, _ = ski_snapshot
    assert list(snap.ski_checkoffs.columns) == list(skischema.CHECKOFF_COLUMNS) and len(snap.ski_checkoffs) == 2
    assert list(snap.ski_coverage.columns) == list(skischema.COVERAGE_COLUMNS) and len(snap.ski_coverage) == 4
    assert list(snap.ski_bookings.columns) == list(skischema.BOOKING_COLUMNS) and len(snap.ski_bookings) == 2
    assert snap.ski_bookings.loc[0, "record_id"] == sf_sample._sf_id("a7Q", 1)
    assert snap.ski_bookings_fields == frozenset({"start", "participants"})
    assert snap.ski_bookings_as_of == "2026-12-07T07:00:00"


def test_approved_coverage_is_time_off_and_marks_the_lesson(ski_snapshot):
    snap, who = ski_snapshot
    added = snap.events[snap.events["source"] == data.COVERAGE_SOURCE]
    assert len(added) == 1  # c1 only: c2 is OFF on the sheet already, c3 has a sub, c4 is still open
    off = added.iloc[0]
    assert off["staff"] == [who] and off["title"] == "Time off" and off["start"].date() == date(2026, 12, 9)
    ev = snap.events
    lesson = ev[(ev["source"] == ski.SOURCE) & (ev["event_type"] == "individual lesson")
                & (ev["start"].dt.date == date(2026, 12, 9)) & (ev["start"].dt.hour < 12)
                & ev["staff"].apply(lambda s: who in s)]
    assert len(lesson) and all(who in a for a in lesson["away"])  # W3's away marks see it


def test_each_new_source_has_an_as_of_and_where_it_stops(ski_snapshot, monkeypatch):
    snap, _ = ski_snapshot
    # This copy is as of Mon Dec 7, 2026, 7:00 AM: judge it on Utah's clock an hour later, whatever the real date.
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 7, 8, 0))
    times = {s.key: s for s in data.source_times(snap)}
    assert times["ski_bookings"].label == "Ski bookings (Salesforce daily log)"
    assert times["ski_bookings"].as_of == "2026-12-07T07:00:00" and times["ski_bookings"].ok
    assert times["ski_bookings"].covers_to == date(2026, 12, 16)
    assert times["ski_coverage"].as_of and times["ski_coverage"].covers_to == date(2026, 12, 11)
    assert times["ski_checkoffs"].as_of and times["ski_checkoffs"].covers_to is None
    assert not any(times[k].stale for k in ("ski_bookings", "ski_coverage", "ski_checkoffs"))
    assert data.stop_text(times["ski_coverage"]) == ("The lesson coverage sheet ends Fri Dec 11; later days aren't "
                                                     "on it yet.")
    # With a copy of each, every source says where it stops but HandsOn Connect's (the sample has none) and the
    # check-offs' (nothing in them is dated): tests/test_programs_board.py's rule once the sample has the copies.
    assert {k for k, s in times.items() if s.covers_to is None} == {"handson", "ski_checkoffs"}
    assert all(s.as_of for k, s in times.items() if k != "handson")


def test_with_no_ski_files_the_fields_are_empty_frames_in_their_columns(tmp_path):
    snap = data.Snapshot("sample", tmp_path, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    assert list(snap.ski_rows.columns) == [*skischema.SHEET_COLUMNS, "event_id"] and snap.ski_rows.empty
    assert list(snap.ski_checkoffs.columns) == list(skischema.CHECKOFF_COLUMNS)
    assert list(snap.ski_coverage.columns) == list(skischema.COVERAGE_COLUMNS)
    assert list(snap.ski_bookings.columns) == list(skischema.BOOKING_COLUMNS)
    assert snap.ski_bookings_fields == frozenset() and snap.ski_bookings_as_of == ""
    times = {s.key: s for s in data.source_times(snap)}
    assert times["ski_bookings"].note == "No copy in this sample yet" and times["ski_bookings"].ok
    assert times["ski_coverage"].note == times["ski_checkoffs"].note == "No copy yet: import the sheet to add it"
    assert not any(s.note.endswith(".") for s in times.values())  # About the data's notes end without a period


# ---------------------------------------------------------------------------
# Stale: check-offs and lesson coverage never raise the banner; the ski bookings do, on the sheet's rule
# ---------------------------------------------------------------------------
def _aged(path, hours: float, now: datetime) -> None:
    stamp = (now - timedelta(hours=hours)).timestamp()
    os.utime(path, (stamp, stamp))


def _banner(times) -> set[str]:
    """What the header's "Some data may be out of date" banner lists (ui.header)."""
    return {s.key for s in times if s.stale or not s.ok}


def test_old_check_offs_and_coverage_are_never_stale_but_old_ski_bookings_are(tmp_path):
    now = datetime(2027, 1, 20, 12, 0)
    for name in (C.SKI_CHECKOFFS_FILE, C.SKI_COVERAGE_FILE, C.SKI_CE_FILE):
        (tmp_path / name).write_text("x\n1\n", encoding="utf-8")
        _aged(tmp_path / name, 24 * 10, now)  # ten days old
    booking = {**dict.fromkeys(skischema.BOOKING_COLUMNS, ""), "date": "2027-01-22"}
    snap = data.Snapshot("real", tmp_path, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(),
                         refreshed_at=now.isoformat(timespec="minutes"), ski_bookings=pd.DataFrame([booking]),
                         ski_bookings_as_of=(now - timedelta(hours=C.STALE_AFTER_HOURS + 2)).isoformat())
    times = data.source_times(snap, now)
    by_key = {s.key: s for s in times}
    assert by_key["ski_checkoffs"].as_of and by_key["ski_coverage"].as_of
    assert {"ski_checkoffs", "ski_coverage"}.isdisjoint(_banner(times))  # kept by hand: never the banner
    assert by_key["ski_ce"].stale  # a sheet the rule does judge, just as old
    assert by_key["ski_bookings"].stale and by_key["ski_bookings"].covers_to == date(2027, 1, 22)  # the daily log
    fresh = data.Snapshot("real", tmp_path, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(),
                          ski_bookings_as_of=(now - timedelta(hours=2)).isoformat())
    assert not {s.key: s for s in data.source_times(fresh, now)}["ski_bookings"].stale


def test_real_mode_says_why_there_are_no_ski_bookings(tmp_path, monkeypatch):
    snap = data.Snapshot("real", tmp_path, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", False)
    note = {s.key: s for s in data.source_times(snap)}["ski_bookings"].note
    assert note == ski_bookings.MATCHING_OFF.rstrip(".") == "Lesson-by-lesson matching is off on this computer"
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    note = {s.key: s for s in data.source_times(snap)}["ski_bookings"].note
    assert note == ski_bookings.NO_FILE.rstrip(".") == "No copy yet: import the ski bookings report to add it"
    (tmp_path / C.SKI_BOOKINGS_FILE).write_bytes(b"\xff\xfe\x00not a csv")  # a copy that can't be read
    bad = data.Snapshot("real", tmp_path, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    unread = {s.key: s for s in data.source_times(bad)}["ski_bookings"]
    assert not unread.ok and unread.note == ski_bookings.UNREADABLE.rstrip(".")


# ---------------------------------------------------------------------------
# The imports: counts only, never a name, initials, a discipline or a number from a cell
# ---------------------------------------------------------------------------
def test_the_import_kinds_are_listed(capsys):
    assert {"ski", "ski-checkoffs", "ski-coverage", "ski-bookings"} <= set(import_schedule.KINDS)
    with pytest.raises(SystemExit):
        import_schedule.main(["--help"])
    out = capsys.readouterr().out
    assert all(kind in out for kind in ("ski-checkoffs", "ski-coverage", "ski-bookings"))


def test_import_ski_keeps_a_dated_copy_and_prints_counts_only(tmp_path, matching_on, monkeypatch, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(C, "SKI_AUDIT_DISCIPLINE", True)
    path = tmp_path / "sheet.xlsx"
    _workbook().save(path)
    raw = tmp_path / "raw"
    import_schedule.main(["ski", str(path), "--raw-dir", str(raw)])
    out = capsys.readouterr().out
    assert "1 day: 2026-12-07 to 2026-12-07)" in out  # a real plural
    assert "2 lines are under a day's grid" in out and "1 lesson has no instructor yet." in out
    assert "Kept a dated copy for what changed (1 copy on file)" in out
    written = pd.read_csv(raw / C.SKI_SCHEDULE_FILE, dtype=str, keep_default_na=False)
    assert list(written.columns) == ski.SNAPSHOT_COLUMNS
    [copy] = list((raw / "snapshots" / "ski").glob("*.csv"))
    kept = pd.read_csv(copy, dtype=str, keep_default_na=False)
    assert list(kept.columns) == [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS]
    assert set(kept["pkey"]) - {""} == set(written["pkey"]) - {""} != set()
    assert set(written["discipline"]) - {""} == {"bi-ski", "mono-ski", "snowboard", "VI"}
    for text in (out, caplog.text):
        assert [w for w in [*NEVER, "T.A.", "bi-ski", "mono-ski", "VI", SECRET] if w in text] == []
    for text in (written.to_csv(index=False), copy.read_text(encoding="utf-8")):
        assert [w for w in [*NEVER, SECRET] if w in text] == []


def test_import_ski_prunes_old_copies(tmp_path, capsys):
    path = tmp_path / "sheet.xlsx"
    _workbook().save(path)
    raw = tmp_path / "raw"
    old = raw / "snapshots" / "ski" / "20200101-070000.csv"
    old.parent.mkdir(parents=True)
    old.write_text(f"{skischema.TAKEN_AT}\n2020-01-01T07:00:00\n", encoding="utf-8")
    import_schedule.main(["ski", str(path), "--raw-dir", str(raw)])
    assert not old.exists() and "(1 copy on file, 1 older one deleted)." in capsys.readouterr().out


STAFF = [person(staff_id_for(n), name=n, department="Ski & Snowboard")
         for n in ("Wren Sample", "Ash Sample", "Lark Sample")]


def _fake_reader(frame: pd.DataFrame, unmatched: int) -> types.ModuleType:
    mod = types.ModuleType("fake_reader")
    mod.calls = []

    def parse_workbook(path, staff):
        mod.calls.append((path, staff))
        return frame, unmatched

    mod.parse_workbook = parse_workbook
    return mod


def _stand_in(monkeypatch, module: str, fake: types.ModuleType) -> None:
    """ski-readers' reader (roundup/sources/<module>.py) replaced by `fake`, whether or not it is here yet."""
    import roundup.sources as sources
    monkeypatch.setitem(sys.modules, f"roundup.sources.{module}", fake)
    monkeypatch.setattr(sources, module, fake, raising=False)


@pytest.mark.parametrize("kind, module, frame, line", [
    ("ski-checkoffs", "ski_checkoffs",
     pd.DataFrame([{"staff_id": "wren-sample", "checkoff": "Bi-ski", "new_hire": ""},
                   {"staff_id": "wren-sample", "checkoff": "Mono-ski", "new_hire": ""},
                   {"staff_id": "ash-sample", "checkoff": "Bi-ski", "new_hire": "1"}]),
     "(3 check-offs for 2 people; 1 new hire)."),
    ("ski-coverage", "ski_coverage",
     pd.DataFrame([{"request_id": "a", "staff_id": "wren-sample", "day": "2026-12-08", "state": "open"},
                   {"request_id": "b", "staff_id": "ash-sample", "day": "2026-12-09", "state": "approved",
                    "sub_staff_id": "lark-sample"}]),
     "(2 requests: 1 open, 0 pending, 1 approved)."),
])
def test_the_check_off_and_coverage_imports_write_staff_ids_and_print_counts(tmp_path, monkeypatch, capsys, kind,
                                                                             module, frame, line):
    """The import's own part, with the reader stood in (ski-readers' tests read the workbooks)."""
    fake = _fake_reader(frame, unmatched=2)
    _stand_in(monkeypatch, module, fake)
    monkeypatch.setattr(import_schedule, "staff_list", lambda raw: staff_df(*STAFF))
    src = tmp_path / "sheet.xlsx"
    src.write_bytes(b"")
    raw = tmp_path / "raw"
    import_schedule.main([kind, str(src), "--raw-dir", str(raw)])
    out = capsys.readouterr().out
    assert line in out and "2 names matched nobody on the staff list and were left out" in out
    assert len(fake.calls) == 1 and list(fake.calls[0][1]["staff_id"]) == [p["staff_id"] for p in STAFF]
    name = C.SKI_CHECKOFFS_FILE if kind == "ski-checkoffs" else C.SKI_COVERAGE_FILE
    written = pd.read_csv(raw / name, dtype=str, keep_default_na=False)
    columns = skischema.CHECKOFF_COLUMNS if kind == "ski-checkoffs" else skischema.COVERAGE_COLUMNS
    assert list(written.columns) == list(columns) and len(written) == len(frame)
    assert "Wren Sample" not in out and "wren-sample" not in out
    assert not (raw / "snapshots").exists()  # only the sheet and the ski bookings keep dated copies


def test_the_check_off_import_needs_a_staff_list_and_a_found_row(tmp_path, monkeypatch):
    fake = _fake_reader(pd.DataFrame(columns=list(skischema.CHECKOFF_COLUMNS)), unmatched=0)
    _stand_in(monkeypatch, "ski_checkoffs", fake)
    src = tmp_path / "sheet.xlsx"
    src.write_bytes(b"")
    raw = tmp_path / "raw"
    with pytest.raises(SystemExit) as no_staff:  # tmp_path isn't data/raw/: no staff list to match against
        import_schedule.main(["ski-checkoffs", str(src), "--raw-dir", str(raw)])
    assert "No staff list" in str(no_staff.value) and fake.calls == []
    monkeypatch.setattr(import_schedule, "staff_list", lambda raw: staff_df(*STAFF))
    with pytest.raises(SystemExit) as nothing:
        import_schedule.main(["ski-checkoffs", str(src), "--raw-dir", str(raw)])
    assert "Found no check-offs" in str(nothing.value) and not (raw / C.SKI_CHECKOFFS_FILE).exists()


# The readers themselves come from ski-readers (roundup/sources/ski_checkoffs.py, ski_coverage.py): once they are
# merged, these two run the imports end to end on invented workbooks laid out as their brief describes (the
# check-offs: instructors by discipline columns, X = checked off, new hires under a NEW_HIRE_WORDS divider; the
# coverage sheet: one request per row under the HEADER_WORDS headings).
def test_import_ski_checkoffs_end_to_end(tmp_path, monkeypatch, capsys):
    reader = pytest.importorskip("roundup.sources.ski_checkoffs")
    monkeypatch.setattr(import_schedule, "staff_list", lambda raw: staff_df(*STAFF))
    words = getattr(reader, "NEW_HIRE_WORDS", ("New hires",))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Instructor", "Bi-ski", "Mono-ski"])
    ws.append(["Wren Sample", "X", ""])
    ws.append(["Ash Sample", "X", "X"])
    ws.append([words if isinstance(words, str) else next(iter(words))])
    ws.append(["Lark Sample", "", "X"])
    ws.append(["Nobody Known", "X", ""])
    wb.save(tmp_path / "checkoffs.xlsx")
    raw = tmp_path / "raw"
    import_schedule.main(["ski-checkoffs", str(tmp_path / "checkoffs.xlsx"), "--raw-dir", str(raw)])
    out = capsys.readouterr().out
    written = pd.read_csv(raw / C.SKI_CHECKOFFS_FILE, dtype=str, keep_default_na=False)
    assert list(written.columns) == list(skischema.CHECKOFF_COLUMNS) and len(written) == 4
    assert set(written["staff_id"]) == {p["staff_id"] for p in STAFF}
    assert set(written.loc[written["new_hire"] == "1", "staff_id"]) == {staff_id_for("Lark Sample")}
    assert "1 name matched nobody on the staff list" in out
    for text in (out, written.to_csv(index=False)):
        assert [w for w in ("Wren Sample", "Ash Sample", "Lark Sample", "Nobody", "Known") if w in text] == []


def test_import_ski_coverage_end_to_end(tmp_path, monkeypatch, capsys):
    pytest.importorskip("roundup.sources.ski_coverage")
    monkeypatch.setattr(import_schedule, "staff_list", lambda raw: staff_df(*STAFF))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "AM/PM", "Resort", "Section", "Instructor", "Sub", "Requested on", "Approved", "Reason",
               "Manager initials"])
    ws.append([datetime(2026, 12, 8), "AM", "Deer Valley", "Single", "Wren Sample", "", datetime(2026, 11, 20), "",
               "Invented family reason", "Q.Q."])
    ws.append([datetime(2026, 12, 9), "PM", "", "Equipment", "Ash Sample", "Lark Sample", datetime(2026, 11, 21),
               datetime(2026, 11, 22), "Invented medical reason", "Q.Q."])
    wb.save(tmp_path / "coverage.xlsx")
    raw = tmp_path / "raw"
    import_schedule.main(["ski-coverage", str(tmp_path / "coverage.xlsx"), "--raw-dir", str(raw)])
    out = capsys.readouterr().out
    written = pd.read_csv(raw / C.SKI_COVERAGE_FILE, dtype=str, keep_default_na=False)
    assert list(written.columns) == list(skischema.COVERAGE_COLUMNS) and len(written) == 2
    assert sorted(written["state"]) == ["approved", "open"]
    assert set(written["staff_id"]) == {staff_id_for("Wren Sample"), staff_id_for("Ash Sample")}
    for text in (out, written.to_csv(index=False)):
        assert [w for w in ("Wren Sample", "Ash Sample", "Lark Sample", "Invented", "Q.Q.") if w in text] == []
