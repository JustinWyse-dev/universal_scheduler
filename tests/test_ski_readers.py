"""The two documents the Ski & Snowboard team keeps by hand: the check-offs and the lesson coverage sheet.

Every name, reason and initial here is invented. The workbooks are built in memory with openpyxl in the layouts
the readers expect (*.xlsx is git-ignored, so none is committed). The readers keep staff ids, check-offs and the
shape of each request; a name that matches nobody, a reason and a manager's initials never reach their output.
"""
from __future__ import annotations

import io
import warnings
from datetime import date, datetime, time

import pandas as pd
import pytest

from roundup import config as C
from roundup import skischema
from roundup.sources import ski_checkoffs, ski_coverage
from tests.conftest import person, staff_df

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.styles import PatternFill  # noqa: E402


def _staff():
    """Instructors with names that share a first name or a last initial, and two volunteers."""
    return staff_df(
        person("aspen-glade", name="Aspen Glade"),
        person("birch-mogul", name="Birch Mogul"),
        person("birch-summit", name="Birch Summit"),
        person("sam-cornice", name="Sam Cornice"),
        person("sam-corduroy", name="Sam Corduroy"),
        person("cedar-piste", name="Cedar Piste"),
        person("dale-rivers", name="Dale Rivers"),
        person("wren-hollow", name="Wren Hollow"),
        person("wren-daisy", role="volunteer", name="Wren Daisy"),
        person("zoe-frost", name="Zoë Frost"),
    )


def _saved(wb) -> io.BytesIO:
    """The workbook as an import reads it: saved, then opened again (fills and ticked boxes survive)."""
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _text(df: pd.DataFrame) -> str:
    return " | ".join(df.astype(str).agg(" ".join, axis=1)) + " | " + " ".join(df.columns)


# ---------------------------------------------------------------------------
# Check-offs
# ---------------------------------------------------------------------------
NOT_KEPT = ["Ember", "Unlisted", "retest", "Ask about level 2", "Sam C."]


def _checkoffs_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Check-offs"
    ws["A1"] = "Ski check-offs 2026-27"
    ws["A2"], ws["B2"] = "X", "checked off"  # the document's key: never an instructor
    for col, text in zip("ABCDE", ["Instructor", "Bi-Ski", "Mono-Ski", "Two Track", "Notes"]):
        ws[f"{col}3"] = text
    rows = [
        ["Aspen Glade", "X", "", "x", ""],
        ["Birch M.", "", " X ", "", ""],             # first name and last initial: Birch Mogul
        ["Sam Cornice", "X", "X", "", "retest"],     # a note is never a check-off
        ["Sam C.", "X", "", "", ""],                 # two Sams with a C: matches nobody
        ["Ember Unlisted", "X", "", "", ""],         # not on the staff list
        ["Wren", "", "X", "", "Ask about level 2"],  # the instructor Wren, never the volunteer
        ["NEW HIRES 2026-27:", "", "", "", ""],
        ["Cedar Piste", "✓", "", "", ""],
        ["Rivers, Dale", True, "", "", ""],          # last name first, a ticked box
        ["Zoe Frost", "", "", "X", ""],              # the staff list writes Zoë
    ]
    for r, values in enumerate(rows, start=4):
        for col, value in zip("ABCDE", values):
            if value != "":
                ws[f"{col}{r}"] = value
    # A second tab: the same person again, and the unlisted name again (counted once).
    ws2 = wb.create_sheet("Snowboard")
    ws2["A1"], ws2["B1"], ws2["C1"] = "Name", "Snowboard", "Ski Bike"
    ws2["A2"], ws2["B2"] = "Aspen Glade", "X"
    ws2["A3"], ws2["C3"] = "Ember Unlisted", "x"
    return wb


def test_checkoffs_one_row_per_x_with_new_hires_under_the_divider():
    rows, unmatched = ski_checkoffs.parse_workbook(_saved(_checkoffs_workbook()), _staff())
    assert list(rows.columns) == list(skischema.CHECKOFF_COLUMNS)
    got = set(map(tuple, rows[list(skischema.CHECKOFF_COLUMNS)].to_numpy()))
    assert got == {
        ("aspen-glade", "Bi-Ski", ""), ("aspen-glade", "Two Track", ""), ("aspen-glade", "Snowboard", ""),
        ("birch-mogul", "Mono-Ski", ""),
        ("sam-cornice", "Bi-Ski", ""), ("sam-cornice", "Mono-Ski", ""),
        ("wren-hollow", "Mono-Ski", ""),
        ("cedar-piste", "Bi-Ski", "1"), ("dale-rivers", "Bi-Ski", "1"), ("zoe-frost", "Two Track", "1"),
    }
    assert unmatched == 2  # "Sam C." and "Ember Unlisted" (on two tabs, one name)


def test_checkoffs_keep_no_name_that_matched_nobody_and_no_note():
    rows, _ = ski_checkoffs.parse_workbook(_saved(_checkoffs_workbook()), _staff())
    text = _text(rows)
    for word in NOT_KEPT:
        assert word.lower() not in text.lower(), word
    assert "wren-daisy" not in text  # a volunteer is never matched


def test_names_match_the_whole_name_then_the_first_name_and_last_initial():
    match = ski_checkoffs.staff_matcher(_staff())
    assert match("Sam Cornice") == "sam-cornice"        # the whole name wins over two Sam C.s
    assert match("sam  CORNICE (new)") == "sam-cornice"
    assert match("Birch M.") == "birch-mogul"           # the initial picks one Birch
    assert match("Birch") == ""                         # two Birches
    assert match("Sam C.") == ""                        # two Sams with a C
    assert match("Sam R.") == ""                        # no Sam's last name starts with R
    assert match("Dale") == "dale-rivers"               # one Dale
    assert match("Dale Ortiz") == ""                    # a last name that disagrees never matches
    assert match("Rivers, Dale") == "dale-rivers"
    assert match("Zoe Frost") == "zoe-frost"            # accents aside
    assert match("Wren") == "wren-hollow"               # the volunteer Wren Daisy never matches
    assert match("Wren D.") == ""
    assert match("") == "" and match(None) == "" and match("12") == ""
    # The staff list as a {staff_id: name} mapping or (staff_id, name) pairs works the same.
    assert ski_checkoffs.staff_matcher({"kit-larch": "Kit Larch"})("Kit L.") == "kit-larch"
    assert ski_checkoffs.staff_matcher([("kit-larch", "Kit Larch")])("kit") == "kit-larch"
    assert ski_checkoffs.staff_matcher(None)("Kit Larch") == ""


def test_checkoff_headings_can_span_two_rows_and_the_name_column_needs_no_heading():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["C1"] = "Sit-ski"            # a heading over two columns ...
    ws.merge_cells("C1:D1")
    ws["E1"] = "Stand-up"
    ws["C2"], ws["D2"], ws["E2"] = "Bi-Ski", "Mono-Ski", "Two Track"  # ... and the columns' own under it
    # A row number, then the name with no heading over it.
    ws["A3"], ws["B3"], ws["D3"], ws["E3"] = 1, "Aspen Glade", "X", "X"
    ws["A4"], ws["B4"], ws["C4"] = 2, "Birch Mogul", "x"
    rows, unmatched = ski_checkoffs.parse_workbook(_saved(wb), _staff())
    got = set(map(tuple, rows[["staff_id", "checkoff"]].to_numpy()))
    assert got == {("aspen-glade", "Mono-Ski"), ("aspen-glade", "Two Track"), ("birch-mogul", "Bi-Ski")}
    assert unmatched == 0 and set(rows["new_hire"]) == {""}


def test_a_new_hires_tab_marks_everyone_on_it():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Instructors"
    ws["A1"], ws["B1"] = "Name", "Bi-Ski"
    ws["A2"], ws["B2"] = "Birch Summit", "X"
    new = wb.create_sheet("New Hires 26-27")
    new["A1"], new["B1"] = "Name", "Bi-Ski"
    new["A2"], new["B2"] = "Cedar Piste", "X"
    new["A3"], new["B3"] = "Birch Summit", "X"  # on both tabs: a new hire
    rows, _ = ski_checkoffs.parse_workbook(_saved(wb), _staff())
    assert set(map(tuple, rows.to_numpy())) == {("birch-summit", "Bi-Ski", "1"), ("cedar-piste", "Bi-Ski", "1")}


def test_a_document_with_no_x_gives_no_rows():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "Instructor", "Bi-Ski"
    ws["A2"], ws["B2"] = "Aspen Glade", "2026-12-01"  # a date is not a check-off (TO CONFIRM)
    rows, unmatched = ski_checkoffs.parse_workbook(_saved(wb), _staff())
    assert rows.empty and list(rows.columns) == list(skischema.CHECKOFF_COLUMNS) and unmatched == 0


# ---------------------------------------------------------------------------
# Lesson coverage
# ---------------------------------------------------------------------------
HEADINGS = ["Timestamp", "Name", "Date", "AM/PM", "Resort", "Section", "Reason", "Sub", "Approved",
            "Manager initials"]
REASON_COL, INITIALS_COL = HEADINGS.index("Reason") + 1, HEADINGS.index("Manager initials") + 1
REASONS = ["Out of town", "Family event", "Moving house", "Away that week", "Car trouble"]
APPROVED_FILL = PatternFill(fill_type="solid", fgColor=C.SKI_COVERAGE_APPROVED_FILLS[0])


def _coverage_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Form Responses 1"
    for c, h in enumerate(HEADINGS, 1):
        ws.cell(1, c, h)
    data = [
        [datetime(2026, 12, 1, 10, 15), "Aspen Glade", datetime(2026, 12, 18), "AM", "Deer Valley", "Equipment",
         REASONS[0], "", "", ""],
        [datetime(2026, 12, 2, 8, 0), "Birch M.", datetime(2026, 12, 19), "PM", "Canyons Village", "Single",
         REASONS[1], "Sam Cornice", "", ""],
        [datetime(2026, 12, 3, 9, 0), "Sam Cornice", datetime(2026, 12, 20), "Full day", "National Ability Center",
         "Priority Booking", REASONS[2], "", datetime(2026, 12, 4), "QZ"],
        [datetime(2026, 12, 4, 9, 0), "Cedar Piste", datetime(2026, 12, 21), "AM", "PCM", "Session",
         REASONS[3], "Aspen Glade", "", "QZ"],
        [datetime(2026, 12, 5, 9, 0), "Ember Unlisted", "12/22/2026", "9:30", "", "", REASONS[4], "TBD", "", ""],
        ["", "", "", "", "", "", "A reason with no request", "", "", "QZ"],  # no date, no instructor: skipped
    ]
    for r, values in enumerate(data, start=2):
        for c, value in enumerate(values, 1):
            if value != "":
                ws.cell(r, c, value)
    ws.cell(5, 2).fill = APPROVED_FILL  # Cedar Piste's request: approved by its fill
    return wb


def _by_day(rows: pd.DataFrame) -> dict[str, dict]:
    return {r["day"]: r for r in rows.to_dict("records")}


def test_coverage_one_row_per_request_with_its_state():
    rows, unmatched = ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    assert list(rows.columns) == list(skischema.COVERAGE_COLUMNS)
    got = _by_day(rows)
    assert list(got) == ["2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22"]
    assert got["2026-12-18"] | {"request_id": ""} == {
        "request_id": "", "staff_id": "aspen-glade", "day": "2026-12-18", "half": "AM", "resort": "DV",
        "section": "Equipment", "requested_on": "2026-12-01", "state": "open", "sub_staff_id": ""}
    assert (got["2026-12-19"]["state"], got["2026-12-19"]["sub_staff_id"]) == ("pending", "sam-cornice")
    assert got["2026-12-19"]["staff_id"] == "birch-mogul" and got["2026-12-19"]["resort"] == "CY"
    approved = got["2026-12-20"]  # the approved date is filled in; a full day; the home mountain
    assert (approved["state"], approved["half"], approved["resort"], approved["section"]) == (
        "approved", "", "", "Priority Booking")
    filled = got["2026-12-21"]  # approved by the cell's fill, with a sub
    assert (filled["state"], filled["sub_staff_id"], filled["resort"]) == ("approved", "aspen-glade", "PCM")
    unknown = got["2026-12-22"]  # a requester who matches nobody: the request stands, without a name
    assert (unknown["staff_id"], unknown["half"], unknown["state"]) == ("", "AM", "open")
    assert unmatched == 1
    assert set(rows["state"]) <= {"open", "pending", "approved"}


class _Watched:
    """A worksheet that notes every cell read."""

    def __init__(self, ws):
        self._ws, self.read = ws, set()

    def __getattr__(self, name):
        return getattr(self._ws, name)

    def cell(self, row, column):
        self.read.add((row, column))
        return self._ws.cell(row, column)


def test_coverage_never_reads_a_reason_or_the_managers_initials():
    ws = openpyxl.load_workbook(_saved(_coverage_workbook())).active
    watched = _Watched(ws)
    found, _ = ski_coverage.parse_sheet(watched, ski_checkoffs.staff_matcher(_staff()))
    assert len(found) == 5
    # Their headings are read (to know not to read them); nothing under them ever is.
    assert {(r, c) for r, c in watched.read if c in (REASON_COL, INITIALS_COL)} == {(1, REASON_COL), (1, INITIALS_COL)}
    rows, _ = ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    text = _text(rows)
    for word in [*REASONS, "A reason with no request", "QZ", "Reason", "initials", "Ember", "Unlisted"]:
        assert word.lower() not in text.lower(), word


def test_coverage_request_ids_are_stable_and_a_copied_request_counts_once():
    first, _ = ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    again, _ = ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    assert list(first["request_id"]) == list(again["request_id"])
    assert first["request_id"].is_unique
    one = first.iloc[0]
    assert one["request_id"] == ski_coverage.request_id(one["staff_id"], one["day"], one["half"],
                                                        one["requested_on"])
    assert ski_coverage.request_id("aspen-glade", "2026-12-18", "AM", "2026-12-02") != one["request_id"]
    # The same request copied to an "Approved" tab, approved there: one request, approved.
    wb = _coverage_workbook()
    copy = wb.create_sheet("Approved")
    for c, h in enumerate(HEADINGS, 1):
        copy.cell(1, c, h)
    for c, value in enumerate([datetime(2026, 12, 1, 10, 15), "Aspen Glade", datetime(2026, 12, 18), "AM",
                               "Deer Valley", "Equipment", "", "", "yes", ""], 1):
        if value != "":
            copy.cell(2, c, value)
    rows, _ = ski_coverage.parse_workbook(_saved(wb), _staff())
    assert len(rows) == 5
    assert _by_day(rows)["2026-12-18"]["state"] == "approved"


@pytest.mark.parametrize("value, half", [
    ("AM", "AM"), ("pm", "PM"), ("Morning", "AM"), ("Full day", ""), ("AM/PM", ""), ("", ""),
    (time(9, 30), "AM"), (time(13, 0), "PM"), ("9:30", "AM"), ("1:00", "PM"), ("9:30-11:30", "AM"),
    ("12:30 PM", "PM"),
])
def test_coverage_half_days(value, half):
    assert ski_coverage._half(value) == half


@pytest.mark.parametrize("value, code", [
    ("Deer Valley", "DV"), ("DV", "DV"), ("deer valley resort", "DV"), ("Canyons Village", "CY"),
    ("Park City Mountain", "PCM"), ("pcm", "PCM"), ("Brighton", "BR"), ("National Ability Center", ""),
    ("Snowbasin", ""), ("", ""),
])
def test_coverage_resorts(value, code):
    assert ski_coverage.resort_code(value) == code


def test_coverage_sections_are_the_sheets_or_nothing():
    assert ski_coverage.section_of("priority booking") == "Priority Booking"
    assert ski_coverage.section_of("Equipment lesson") == "Equipment"
    assert ski_coverage.section_of("Ski") == ""


@pytest.mark.parametrize("value, iso", [
    ("12/18", "2026-12-18"), ("Dec 18", "2026-12-18"), ("Fri 12.18", "2026-12-18"), ("18/12", "2026-12-18"),
    ("1/5", "2027-01-05"),  # after New Year: the next January, not this one
    ("12/18/26", "2026-12-18"), ("2026-12-18", "2026-12-18"), ("Friday, December 18, 2026", "2026-12-18"),
    ("13/13", ""), ("TBD", ""), ("Aspen", ""), ("46000", ""), (46000, ""), ("9:30", ""), (None, ""),
])
def test_coverage_dates_written_without_a_year_take_the_nearest_one(value, iso):
    assert ski_coverage._iso(value, near=date(2026, 12, 20)) == iso


def test_a_lesson_date_without_a_year_follows_its_request_date():
    wb = openpyxl.Workbook()
    ws = wb.active
    for c, h in enumerate(["Requested on", "Instructor", "Date"], 1):
        ws.cell(1, c, h)
    for r, (asked, day) in enumerate([(datetime(2026, 12, 20), "1/5"), (datetime(2026, 1, 2), "1/5")], start=2):
        ws.cell(r, 1, asked)
        ws.cell(r, 2, "Aspen Glade")
        ws.cell(r, 3, day)
    rows, _ = ski_coverage.parse_workbook(_saved(wb), _staff())
    assert list(zip(rows["requested_on"], rows["day"])) == [("2026-01-02", "2026-01-05"),
                                                           ("2026-12-20", "2027-01-05")]


def test_coverage_takes_the_more_specific_of_two_headings_for_one_field():
    wb = openpyxl.Workbook()
    ws = wb.active
    for c, h in enumerate(["Date", "Name", "Lesson date", "AM/PM", "Timestamp", "Requested on"], 1):
        ws.cell(1, c, h)
    for c, v in enumerate([datetime(2026, 12, 5), "Aspen Glade", datetime(2026, 12, 18), "PM",
                           datetime(2026, 12, 4, 10), datetime(2026, 12, 3)], 1):
        ws.cell(2, c, v)
    rows, _ = ski_coverage.parse_workbook(_saved(wb), _staff())
    assert rows[["staff_id", "day", "half", "requested_on"]].to_dict("records") == [
        {"staff_id": "aspen-glade", "day": "2026-12-18", "half": "PM", "requested_on": "2026-12-03"}]


def test_a_tab_without_date_and_instructor_headings_is_not_read():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"] = "Notes", "Reason"
    ws["A2"], ws["B2"] = "Aspen Glade", REASONS[0]
    rows, unmatched = ski_coverage.parse_workbook(_saved(wb), _staff())
    assert rows.empty and list(rows.columns) == list(skischema.COVERAGE_COLUMNS) and unmatched == 0


def test_the_readers_print_nothing(capsys):
    ski_checkoffs.parse_workbook(_saved(_checkoffs_workbook()), _staff())
    ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    assert capsys.readouterr() == ("", "")


def test_openpyxl_warnings_never_reach_the_console(monkeypatch, capsys):
    """openpyxl warns with a tab's name in some messages, and a tab can be named for a person."""
    real = openpyxl.load_workbook

    def noisy(*args, **kwargs):
        warnings.warn("Cell 'Ember Unlisted':B3 is part of a merged range but has a comment which will be removed")
        return real(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", noisy)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        checkoffs, _ = ski_checkoffs.parse_workbook(_saved(_checkoffs_workbook()), _staff())
        coverage, _ = ski_coverage.parse_workbook(_saved(_coverage_workbook()), _staff())
    assert not checkoffs.empty and not coverage.empty
    assert [str(w.message) for w in caught] == []
    assert capsys.readouterr() == ("", "")
