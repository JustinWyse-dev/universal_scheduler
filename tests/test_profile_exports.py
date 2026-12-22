"""roundup/profile_exports.py: the profile of NAC's ski exports, written without a name.

Every export here is invented and saved under pytest's tmp_path (outside the repository); nothing reads
data_private. The names, initials and numbers below must reach neither what the command prints nor PROFILE.md.
"""
from __future__ import annotations

import re
import warnings
from datetime import datetime, time

import pytest

from roundup import config as C
from roundup import profile_exports as pe

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.styles import PatternFill  # noqa: E402

# Invented: two- to five-letter names and initials, longer names and appointment numbers.
SECRETS = ["Bo", "Kip", "Juno", "Wren", "Quill", "ZQ", "YJ", "Marigold", "Thistlewood", "Bartholomew", "Quince",
           "Yarrow", "28082", "28083", "12345"]
RED, YELLOW, PINK = "FFFF0000", "FFFFFF00", "FFF4CCCC"


def _leaks(text: str) -> list[str]:
    return [s for s in SECRETS if re.search(rf"(?<![0-9A-Za-z]){re.escape(s)}(?![0-9A-Za-z])", text, re.I)]


def _fill(cell, color):
    cell.fill = PatternFill(fill_type="solid", fgColor=color)


def _exports(folder):
    """Three invented exports: a ski schedule with four tabs, a Salesforce report as CSV and a check-off document
    saved under an instructor's name."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "MON 12-7"
    ws["A1"] = "Ski Schedule"
    for col, text in zip("ABCDEFGHIJ", ["Time", "Instructor", "Init", "Participant", "Lesson Type", "Where",
                                        "AM/PM", "Wren", "Notes", "Status"]):
        ws[f"{col}2"] = text
    rows = {
        3: ["9:00 AM", "Bo", "ZQ", "Marigold Thistlewood BI SKI (28082)", "Ski", "DV", "AM", "x",
            "Kip asked to swap", "Registered"],
        4: ["1:00 PM", "Kip", "YJ", "Bartholomew Quince", "Sit-ski", "CY", "PM", "", "", "Hold 12345"],
        5: ["Quill"],          # a name alone on its row
        6: ["NEW HIRES"],
        7: ["9:00 AM", "Juno", "YJ", 28082, "Snowboard", "PCM", "AM", "", "", "Registered"],
    }
    for r, values in rows.items():
        for col, value in zip("ABCDEFGHIJ", values):
            if value != "":
                ws[f"{col}{r}"] = value
    _fill(ws["A3"], RED)
    _fill(ws["D4"], RED)
    _fill(ws["B7"], YELLOW)
    named = wb.create_sheet("Kip")  # a tab named for a person, with names over its columns
    named["A1"], named["B1"] = "Juno", "Bo"
    named["A2"], named["B2"] = "Bi-Ski", "x"
    key = wb.create_sheet("Key")
    for r, (text, color) in enumerate([("Key", None), ("No instructor", RED), ("Needs volunteer", YELLOW),
                                       ("Offered", PINK)], start=1):
        key[f"A{r}"] = text
        if color:
            _fill(key[f"A{r}"], color)
    dated = wb.create_sheet("Juno 12-8")  # a name and a date
    dated["A1"], dated["B1"] = "Time", "Instructor"
    dated["A2"], dated["B2"] = "9:00 AM", "Wren"
    wb.save(folder / "Ski schedule.xlsx")

    (folder / "daily log.csv").write_text(
        "Participant Name,Init,Registration Status,Resort,Record Id,Appointment\n"
        "Marigold Thistlewood,ZQ,Registered,Deer Valley,a0X5e000001AbCdEAA,28082\n"
        "Bartholomew Quince,YJ,Waitlist/Request – Cancelled,Canyons,a0X5e000001AbCdEAB,28083\n", encoding="utf-8")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"], ws["B1"] = "Instructor", "Bi-Ski"
    ws["A2"], ws["B2"] = "Juno", "X"
    ws["A3"] = "New hires"
    ws["A4"], ws["B4"] = "Kip", "X"
    wb.save(folder / "Yarrow.xlsx")


@pytest.fixture
def profiled(tmp_path, monkeypatch, capsys):
    """(what the command printed, PROFILE.md) for the invented exports, as if git ignored tmp_path."""
    _exports(tmp_path)
    monkeypatch.setattr(pe, "is_ignored", lambda path: True)
    assert pe.main([str(tmp_path)]) == 0
    out = capsys.readouterr()
    return out.out + out.err, (tmp_path / pe.PROFILE_FILE).read_text(encoding="utf-8")


def test_no_name_initials_or_appointment_number_reaches_the_screen_or_the_profile(profiled):
    printed, profile = profiled
    assert _leaks(printed) == []
    assert _leaks(profile) == []


def test_the_command_prints_only_counts_and_fill_colors(profiled):
    printed, _ = profiled
    assert printed.splitlines() == [
        "Read 3 files: 5 tabs, 22 rows.",
        f"Fill colors: {RED} in 3 cells, {YELLOW} in 2 cells, {PINK} in 1 cell.",
        "Wrote PROFILE.md beside them. Read it before you pass anything on.",
    ]


def test_allowed_columns_and_known_codes_show_their_values(profiled):
    _, profile = profiled
    # Allowed headings show every value, known or not; a number of four digits or more is masked.
    assert "E, Lesson Type: text 3, empty 2. Values: `Ski` 1, `Sit-ski` 1, `Snowboard` 1." in profile
    assert "G, AM/PM: text 3, empty 2. Values: `AM` 2, `PM` 1." in profile
    assert ("J, Status: text 3, empty 2; a 4- to 6-digit number in the text: 1 cell. Values: `Registered` 2, "
            "`Hold #####` 1.") in profile
    assert ("C, Registration Status: text 2. Values: `Registered` 1, `Waitlist/Request – Cancelled` 1. (A dash in "
            "these is an en or em dash, not a hyphen.)") in profile
    assert "D, Resort: text 2. Values: `Deer Valley` 1, `Canyons` 1." in profile
    # A column of resort codes shows them under a heading Roundup doesn't know.
    assert "F, (heading not shown): text 3, empty 2. Values: `DV` 1, `CY` 1, `PCM` 1." in profile
    # Other columns show only what kind of value they hold.
    assert "B, Instructor: text 3, empty 2; fills: FFFFFF00 in 1 cell." in profile
    assert ("D, Participant: number 1, text 2, empty 2; a 4- to 6-digit number in the text: 1 cell; fills: FFFF0000 "
            "in 1 cell.") in profile
    assert "E, Record Id: text 2; like a Salesforce record id: 2 cells." in profile
    assert "F, (heading not shown): number 2." in profile  # the appointment numbers
    assert "A, Participant Name: text 2." in profile


def test_tabs_files_headings_and_lone_rows_show_only_in_known_words(profiled):
    _, profile = profiled
    assert "## File 1 of 3: `daily log.csv`" in profile
    assert "## File 2 of 3: `Ski schedule.xlsx`, 4 tabs" in profile
    assert "## File 3 of 3, a .xlsx file (its name not shown), 1 tab" in profile
    tabs = re.findall(r"^### (.+)$", profile, re.M)
    assert tabs == ["MON 12-7", "tab 2", "Key", "tab 4", "Sheet1"]
    assert "- 7 rows with something in it. Heading row: 2, with 5 rows under it." in profile
    assert "H, (heading not shown): text 1, empty 4." in profile  # a column headed by a person's name
    assert ("- Rows with one filled cell: `Ski Schedule` (row 1); `NEW HIRES` (row 6); 1 other row not shown "
            "(a number, or a word Roundup doesn't know).") in profile
    assert "- 2 rows with something in it. No heading row found: the columns below count every row." in profile
    assert "`New hires` (row 3)" in profile


def _profile_of(folder, monkeypatch) -> str:
    monkeypatch.setattr(pe, "is_ignored", lambda path: True)
    assert pe.main([str(folder)]) == 0
    return (folder / pe.PROFILE_FILE).read_text(encoding="utf-8")


def test_initials_that_look_like_resort_codes_and_a_reason_after_cancelled_never_show(tmp_path, monkeypatch):
    (tmp_path / "daily log.csv").write_text(
        "Init,Participant Status,Where,Cancellation Reason\n"
        "BR,Registered,DV,Cancelled - Illness\n"
        "DV,Waitlist,CY,Cancelled - Moving house\n", encoding="utf-8")
    profile = _profile_of(tmp_path, monkeypatch)
    lines = profile.splitlines()
    assert "  - A, (heading not shown): text 2." in lines  # initials under "Init", though "BR" and "DV" are codes
    assert "  - B, Participant Status: text 2. Values: `Registered` 1, `Waitlist` 1." in lines
    assert "  - C, (heading not shown): text 2. Values: `DV` 1, `CY` 1." in lines  # a column of resort codes
    assert "  - D, Cancellation Reason: text 2." in lines
    assert "`BR`" not in profile and "Illness" not in profile and "Moving" not in profile


def test_a_phone_number_never_shows(tmp_path, monkeypatch):
    (tmp_path / "coverage.csv").write_text(
        "Status,Lesson Type\nCall 435-555-2026,Ski\nRegistered,Snowboard\nContact 801-555-2026,\n", encoding="utf-8")
    profile = _profile_of(tmp_path, monkeypatch)
    assert "555" not in profile and "435" not in profile and "801" not in profile
    assert ("Values: `Call ###-###-####` 1, `Registered` 1, `Contact ###-###-####` 1." in profile)
    assert "- Rows with one filled cell: 1 other row not shown" in profile
    assert not pe.known_words("Contact 801-555-2026") and not pe.known_words("Contact 555-0142")
    assert pe.known_words("Season 2026-27") and pe.known_words("Week of 12/14/2026")


def test_a_column_to_delete_from_the_export_is_marked(tmp_path, monkeypatch):
    """The audit's step 1: health, age and contact columns are deleted before the exports are saved."""
    (tmp_path / "daily log.csv").write_text(
        "Resort,Participant Age,Medical Notes,Phone\nDV,12,Juno: none,555-0142\n", encoding="utf-8")
    profile = _profile_of(tmp_path, monkeypatch)
    lines = profile.splitlines()
    mark = "its heading looks like health, age, contact or payment details: delete this column from the export."
    assert "  - A, Resort: text 1. Values: `DV` 1." in lines
    assert f"  - B, (heading not shown): number 1; {mark}" in lines
    assert f"  - C, (heading not shown): text 1; {mark}" in lines
    assert f"  - D, (heading not shown): text 1; {mark}" in lines
    assert "Juno" not in profile and "0142" not in profile


def test_lone_rows_show_start_times_and_layout_words_only(tmp_path, monkeypatch):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for r, text in enumerate(["9:00-11:30", "EQUIPMENT", "Juno Quill", "9:00 AM", "12:30 PM - 3 PM", "Park", "BR"],
                             start=1):
        ws[f"A{r}"] = text  # "Park" a surname alone on its row, "BR" initials
    wb.save(tmp_path / "Ski schedule.xlsx")
    profile = _profile_of(tmp_path, monkeypatch)
    assert ("- Rows with one filled cell: `9:00-11:30` (row 1); `EQUIPMENT` (row 2); `9:00 AM` (row 4); "
            "`12:30 PM - 3 PM` (row 5); 3 other rows not shown (a number, or a word Roundup doesn't know).") in profile
    assert _leaks(profile) == [] and "Park" not in profile and "`BR`" not in profile


def test_openpyxl_warnings_never_reach_the_console(tmp_path, monkeypatch, capsys):
    """openpyxl warns with a tab's name in some messages, and a tab can be named for a person."""
    _exports(tmp_path)
    monkeypatch.setattr(pe, "is_ignored", lambda path: True)
    real = openpyxl.load_workbook

    def noisy(*args, **kwargs):
        warnings.warn("Print area cannot be set to Defined name: 'Juno Quill'!$A$1.")
        return real(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", noisy)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert pe.main([str(tmp_path)]) == 0
    assert [str(w.message) for w in caught] == []
    printed = capsys.readouterr()
    assert _leaks(printed.out + printed.err) == []


def test_fills_are_counted_with_what_roundup_reads_them_as(profiled):
    _, profile = profiled
    assert (f"Fills in every file: {RED} in 3 cells (the ski sheet reads it as a lesson with no instructor); "
            f"{YELLOW} in 2 cells (the ski sheet reads it as a lesson that needs a volunteer); "
            f"{PINK} in 1 cell (the ski sheet reads it as a shift offered).") in profile
    assert pe.fill_meaning(C.SKI_COVERAGE_APPROVED_FILLS[0]) == "the lesson coverage sheet reads it as approved"
    assert pe.fill_meaning("FF123456") == "not read by Roundup"


def test_a_folder_git_doesnt_ignore_is_refused(tmp_path, capsys):
    """The real check: tmp_path is outside the repository, so git can't say it is ignored."""
    _exports(tmp_path)
    with pytest.raises(SystemExit) as stop:
        pe.main([str(tmp_path)])
    assert str(stop.value.code).startswith("Stopped: git doesn't ignore this folder")
    assert not (tmp_path / pe.PROFILE_FILE).exists()
    assert capsys.readouterr().out == ""


def test_every_file_must_be_ignored_too(tmp_path, monkeypatch):
    _exports(tmp_path)
    monkeypatch.setattr(pe, "is_ignored", lambda path: path.name != "Yarrow.xlsx")
    with pytest.raises(SystemExit) as stop:
        pe.main([str(tmp_path)])
    assert "Stopped" in str(stop.value.code)
    assert not (tmp_path / pe.PROFILE_FILE).exists()


def test_no_folder_no_exports_and_a_broken_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pe, "is_ignored", lambda path: True)
    with pytest.raises(SystemExit) as stop:
        pe.main([str(tmp_path / "missing")])
    assert str(stop.value.code).startswith("No folder there")
    with pytest.raises(SystemExit) as stop:
        pe.main([str(tmp_path)])
    assert str(stop.value.code) == "Found no .xlsx or .csv files in that folder."
    (tmp_path / "Broken.xlsx").write_bytes(b"not a workbook")
    (tmp_path / "~$Broken.xlsx").write_bytes(b"Excel's lock file")
    assert pe.main([str(tmp_path)]) == 0
    assert "1 file couldn't be read: PROFILE.md says which." in capsys.readouterr().out
    profile = (tmp_path / pe.PROFILE_FILE).read_text(encoding="utf-8")
    assert "## File 1 of 1, a .xlsx file (its name not shown)" in profile
    assert "Couldn't be read (BadZipFile)." in profile


def test_inside_the_repository_git_decides():
    assert pe.is_ignored(C.ROOT / "data_private" / "schedule-sources" / "ski" / pe.PROFILE_FILE)
    assert not pe.is_ignored(C.ROOT / "docs" / pe.PROFILE_FILE)


def test_without_git_the_gitignore_decides(tmp_path, monkeypatch):
    (tmp_path / ".gitignore").write_text("# exports\ndata_private/\n/local/\n*.xlsx\n!keep/\n", encoding="utf-8")
    monkeypatch.setattr(pe.C, "ROOT", tmp_path)

    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(pe.subprocess, "run", no_git)
    assert pe.is_ignored(tmp_path / "data_private" / "ski" / pe.PROFILE_FILE)
    assert pe.is_ignored(tmp_path / "local" / pe.PROFILE_FILE)
    assert not pe.is_ignored(tmp_path / "docs" / pe.PROFILE_FILE)
    assert not pe.is_ignored(tmp_path / "keep" / pe.PROFILE_FILE)
    assert not pe.is_ignored(tmp_path.parent / "elsewhere" / pe.PROFILE_FILE)


@pytest.mark.parametrize("name, label", [
    ("MON 12-7", "MON 12-7"), ("12/7", "12/7"), ("Dec 7", "Dec 7"), ("Saturday 12.19.26", "Saturday 12.19.26"),
    ("Form Responses 1", "Form Responses 1"), ("  key ", "key"), ("Kip", "tab 9"), ("Juno 12-8", "tab 9"),
    ("2026", "tab 9"), ("May", "tab 9"), ("ZQ", "tab 9"),
])
def test_tab_names(name, label):
    assert pe.tab_label(name, 9) == label


@pytest.mark.parametrize("value, what", [
    (None, "empty"), ("  ", "empty"), (True, "true/false"), ("FALSE", "true/false"), (datetime(2026, 12, 7), "date"),
    ("12/7/2026", "date"), ("2026-12-07", "date"), ("Dec 7", "date"), (time(9, 0), "time"), ("9:00 AM", "time"),
    ("1 pm", "time"), (28082, "number"), ("1,250", "number"), ("Kip", "text"), ("Bi-Ski 2", "text"),
    ("9:00-11:30", "time"), ("9-11:30", "time"), ("9 AM - 12 PM", "time"), ("9:30 to 11:30", "time"),
    ("12-7", "date"), ("9 - 11", "text"),
])
def test_kinds(value, what):
    assert pe.kind(value) == what


def test_words_roundup_knows():
    assert pe.known_words("NEW HIRES") and pe.known_words("Ski check-offs 2026-27") and pe.known_words("Bi-Ski 2")
    assert pe.known_words("9:00 AM") and pe.known_words(datetime(2026, 12, 7)) and pe.known_words("Season 2026")
    for value in ("Kip", "ZQ", "Juno Bi-Ski", "Lesson 28082", "28082", 28082, "Lesson 1205", "Zoë"):
        assert not pe.known_words(value), value
    # Resort names and codes aren't words: a lone "Park" can be a surname, "BR" initials. As whole values in a
    # resort column, or a column of known codes, they still show (test_allowed_columns_and_known_codes...).
    for value in ("Park", "BR", "Brighton", "Deer Valley", "Park City"):
        assert not pe.known_words(value), value
    assert pe.is_known_code("Deer Valley") and pe.is_known_code("BR") and pe.is_known_code("Park City Mountain")


def test_headings_whose_values_show():
    assert pe.allowed_heading("Registration Status") and pe.allowed_heading("AM/PM")
    assert pe.allowed_heading("Lesson Type") and pe.allowed_heading("resort")
    for heading in ("Notes / Status", "Instructor Status", "Instructor", "Participant Name", "", None):
        assert not pe.allowed_heading(heading), heading
    assert pe.is_known_code("Waitlist/Request - Cancelled") and pe.is_known_code("waitlist/request – cancelled")
    assert pe.is_known_code("Cancelled by NAC") and pe.is_known_code("Canyons Village")
    assert not pe.is_known_code("Kip") and not pe.is_known_code("Bi-Ski")
    # A status that starts with Cancelled, but with a name or a reason after it, isn't a code.
    assert not pe.is_known_code("Cancelled - Juno Quill") and not pe.is_known_code("Cancelled - Illness")
    assert pe.code_column("Where", ["DV", "CY"]) and pe.code_column("Participant Status", ["Registered"])
    assert not pe.code_column("Init", ["BR", "DV"]) and not pe.code_column("Rider", ["PCM"])
