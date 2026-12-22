"""Salesforce's ski bookings (roundup/salesforce/ski_bookings.py): the sample fixture, the daily log's export and
its import through the mapping's [ski_bookings] allowlist.

Every name, number and record here is invented, and every file is written to pytest's own temporary folder.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time

import pandas as pd
import pytest

from roundup import config as C
from roundup import import_schedule, skikey, skischema
from roundup.salesforce import records, sample, ski_bookings
from roundup.salesforce.mapping import MappingError

openpyxl = pytest.importorskip("openpyxl")

# Invented participants (names that must never be kept, printed or logged) and invented cells beside them.
NAMES = ["Tove Alder", "Pell Birch", "Quin Cedar", "Rue Dove", "Sol Elm"]
NEVER = [*NAMES, "Tove", "Alder", "Pell", "Birch", "Quin", "Cedar", "Rue Dove", "Elm",
         "Invented allergy note", "555-0100", "Wheelchair transfer"]
HEADERS = ["Reservation ID", "Lesson Date", "AM/PM", "Start Time", "Campaign Name", "Adaptive Equipment", "Discipline",
           "Resort", "Registration Status", "Group Booking", "Participant Name", "Created Date",
           "Medical Notes", "Phone"]  # the last two are never mapped
MAPPING = """
[ski_bookings]
label = "Ski bookings (Salesforce daily log)"
verified = false

[ski_bookings.columns]
record_id = "Reservation ID"
date = "Lesson Date"
half = "AM/PM"
start = "Start Time"
campaign = "Campaign Name"
equipment = "Adaptive Equipment"
discipline = "Discipline"
resort = "Resort"
status = "Registration Status"
group = "Group Booking"
participant = "Participant Name"
created = "Created Date"
"""


def _id(n: int) -> str:
    return sample._sf_id("a7Q", n)  # an invented 18-character Id


def _export(path):
    """The daily log as Salesforce exports a report: a title, the header, one row per participant, a total."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ski and Snowboard daily log"
    ws.append(["Ski and Snowboard daily log (invented)"])
    ws.append([])
    ws.append(HEADERS)
    rows = [
        [_id(1), datetime(2026, 12, 8), "AM", time(9, 30), "2026-27 Priority Booking - Ski", "No", "", "Deer Valley",
         "Registered", "No", "Tove Alder", datetime(2026, 11, 20, 10, 15), "Invented allergy note", "555-0100"],
        [_id(2), datetime(2026, 12, 8), "PM", "1:00 PM", "Equipment Lessons", "Yes", "Bi-Ski", "Canyons Village",
         "Waitlist Registered", "", "Pell Birch", "2026-11-21", "Wheelchair transfer", ""],
        # A group with two participant rows, then a group with none.
        [_id(3), datetime(2026, 12, 9), "AM", "9:00 AM", "Single Lessons", "No", "", "National Ability Center",
         "Registered", "Yes", "Quin Cedar", "2026-11-22", "", ""],
        [_id(3), datetime(2026, 12, 9), "AM", "9:00 AM", "Single Lessons", "No", "", "National Ability Center",
         "Registered", "Yes", "Rue Dove", "2026-11-22", "", ""],
        [_id(4), datetime(2026, 12, 9), "PM", "", "Session 1", "No", "", "Park City Mountain", "Scheduled", "Yes",
         "", "2026-11-23", "", ""],
        [_id(5), datetime(2026, 12, 10), "AM", "10:00", "Single Lessons", "No", "Mono", C.SKI_DEFAULT_LOCATION,
         "Cancelled - Weather", "No", "Sol Elm", "2026-11-24", "", ""],
        ["Grand Totals (6 records)"],
    ]
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


@pytest.fixture
def mapping_file(tmp_path):
    path = tmp_path / "mapping.toml"
    path.write_text(MAPPING, encoding="utf-8")
    return path


@pytest.fixture
def matching_on(monkeypatch):
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    monkeypatch.setenv(skikey.SECRET, "an-invented-test-secret")


# ---------------------------------------------------------------------------
# The sample backend: Salesforce-shaped records
# ---------------------------------------------------------------------------
def _fixture(folder, rows: list[dict], fields=("resort", "start", "equipment", "participants"),
             as_of="2026-12-07T07:00:00"):
    recs = [records.make_record("Sample_Ski_Booking__c", _id(i),
                                {c: r.get(c, "") for c in skischema.BOOKING_COLUMNS if c != "record_id"})
            for i, r in enumerate(rows, start=1)]
    body = records.query_response(recs, as_of)
    body["fields"] = list(fields)
    (folder / "salesforce").mkdir(parents=True, exist_ok=True)
    (folder / "salesforce" / ski_bookings.FIXTURE).write_text(json.dumps(body), encoding="utf-8")


def test_the_sample_backend_reads_records_with_their_id_as_record_id(tmp_path):
    _fixture(tmp_path, [
        {"booking_key": "skb-1", "date": "2026-12-08", "half": "AM", "start": "09:30", "section": "Single",
         "equipment": "0", "resort": "DV", "status": "Registered", "initials": "T.A.", "pkey": "s-0001"},
        {"booking_key": "skb-2", "date": "2026-12-15", "half": "PM", "status": "Waitlist", "group": "1",
         "participants": "0", "pkey": "s-0002"}])
    reader, why = ski_bookings.get_reader("sample", tmp_path)
    assert why == "" and isinstance(reader, ski_bookings.SkiBookingsReader) and reader.mode == "sample"
    rows = reader.rows()
    assert list(rows.columns) == list(ski_bookings.COLUMNS) == list(skischema.BOOKING_COLUMNS)
    assert list(rows["record_id"]) == [_id(1), _id(2)] and len(_id(1)) == 18
    assert rows.loc[0, "pkey"] == "s-0001" and rows.loc[1, "participants"] == "0"
    assert reader.fields == frozenset({"resort", "start", "equipment", "participants"})
    assert reader.as_of == "2026-12-07T07:00:00"
    assert list(reader.rows(date(2026, 12, 7), date(2026, 12, 13))["booking_key"]) == ["skb-1"]
    # Every record is Salesforce-shaped: its url ends with its Id.
    body = json.loads((tmp_path / "salesforce" / ski_bookings.FIXTURE).read_text(encoding="utf-8"))
    assert all(r["attributes"]["url"].endswith(r["Id"]) for r in body["records"])


def test_get_reader_says_why_there_is_none(tmp_path, monkeypatch):
    assert ski_bookings.get_reader("sample", tmp_path) == (None, ski_bookings.NO_SAMPLE)
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", False)
    pd.DataFrame(columns=ski_bookings.COLUMNS).to_csv(tmp_path / C.SKI_BOOKINGS_FILE, index=False)
    assert ski_bookings.get_reader("real", tmp_path) == (None, ski_bookings.MATCHING_OFF)  # a file, but off here
    assert ski_bookings.MATCHING_OFF == "Lesson-by-lesson matching is off on this computer."
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    reader, why = ski_bookings.get_reader("real", tmp_path)
    assert why == "" and reader.mode == "export"
    (tmp_path / C.SKI_BOOKINGS_FILE).unlink()
    assert ski_bookings.get_reader("real", tmp_path) == (None, ski_bookings.NO_FILE)
    (tmp_path / "salesforce").mkdir()
    (tmp_path / "salesforce" / ski_bookings.FIXTURE).write_text("{not json", encoding="utf-8")
    assert ski_bookings.get_reader("sample", tmp_path) == (None, ski_bookings.UNREADABLE)


# ---------------------------------------------------------------------------
# The export: read through the mapping's allowlist only
# ---------------------------------------------------------------------------
def test_nothing_is_read_or_imported_while_matching_is_off(tmp_path, mapping_file, monkeypatch):
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", False)
    monkeypatch.setenv(skikey.SECRET, "an-invented-test-secret")
    opened = []
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: opened.append(a))
    with pytest.raises(ski_bookings.MatchingOff) as off:
        ski_bookings.import_xlsx(_export(tmp_path / "log.xlsx"), mapping_file)
    assert str(off.value) == "Lesson-by-lesson matching is off on this computer. Nothing was imported."
    assert opened == []  # the workbook was never opened
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    monkeypatch.delenv(skikey.SECRET)
    with pytest.raises(ski_bookings.MatchingOff) as no_key:
        ski_bookings.import_xlsx(tmp_path / "log.xlsx", mapping_file)
    assert "ROUNDUP_MATCH_KEY" in str(no_key.value) and "Nothing was imported." in str(no_key.value)
    assert opened == []


def test_the_import_keeps_the_allowlisted_columns_and_counts_a_groups_participants(tmp_path, mapping_file,
                                                                                    matching_on):
    rows = ski_bookings.import_xlsx(_export(tmp_path / "log.xlsx"), mapping_file)
    # Disciplines are off here: the column isn't kept, though the mapping names it.
    assert list(rows.columns) == [c for c in skischema.BOOKING_COLUMNS if c != "discipline"]
    by_id = rows.set_index("record_id")
    one = by_id.loc[_id(1)]
    assert (one["date"], one["half"], one["start"], one["section"], one["equipment"], one["resort"]) == \
        ("2026-12-08", "AM", "09:30", "Priority Booking", "0", "DV")
    assert one["status"] == "Registered" and one["group"] == "" and one["participants"] == ""
    assert one["initials"] == "T.A." and one["pkey"] == skikey.key("Tove Alder") and len(one["pkey"]) == 16
    assert one["created"] == "2026-11-20T10:15"
    two = by_id.loc[_id(2)]
    assert (two["half"], two["start"], two["section"], two["equipment"], two["resort"], two["status"]) == \
        ("PM", "13:00", "Equipment", "1", "CY", "Waitlist Registered")
    # A group: its two participant rows are one booking, counted; the group is keyed by both people.
    group = by_id.loc[_id(3)]
    assert len(rows[rows["record_id"] == _id(3)]) == 1
    assert (group["group"], group["participants"], group["resort"], group["section"]) == ("1", "2", "", "Single")
    assert group["initials"] == "Q.C. & R.D."
    assert group["pkey"] == skikey.combined(["Rue Dove", "Quin Cedar"]) == skikey.combined(["Quin Cedar", "Rue Dove"])
    empty = by_id.loc[_id(4)]  # a group with no participant rows yet (AUD-11's reminder)
    assert (empty["participants"], empty["initials"], empty["pkey"], empty["resort"], empty["section"]) == \
        ("0", "", "", "PCM", "Session")
    last = by_id.loc[_id(5)]
    assert last["resort"] == "" and last["status"] == "Cancelled - Weather"  # the home mountain by its own name
    assert len(rows) == 5 and rows["booking_key"].is_unique
    text = rows.to_csv(index=False)
    assert [w for w in NEVER if w in text] == []  # no name, and nothing from an unmapped column


def test_disciplines_are_kept_only_with_their_switch_and_only_as_a_generic_term(tmp_path, mapping_file, matching_on,
                                                                                 monkeypatch):
    path = _export(tmp_path / "log.xlsx")
    assert ski_bookings._fields(ski_bookings.load_bookings_mapping(mapping_file)) == \
        frozenset({"resort", "start", "equipment", "participants"})
    monkeypatch.setattr(C, "SKI_AUDIT_DISCIPLINE", True)
    rows = ski_bookings.import_xlsx(path, mapping_file).set_index("record_id")
    assert rows.loc[_id(2), "discipline"] == "bi-ski" and rows.loc[_id(5), "discipline"] == "mono-ski"
    assert "discipline" in ski_bookings._fields(ski_bookings.load_bookings_mapping(mapping_file))


def test_a_mapping_without_optional_columns_leaves_them_out(tmp_path, matching_on):
    path = tmp_path / "small.toml"
    path.write_text('[ski_bookings]\n[ski_bookings.columns]\ndate = "Lesson Date"\nstatus = "Registration Status"\n'
                    'participant = "Participant Name"\nhalf = "AM/PM"\n', encoding="utf-8")
    rows = ski_bookings.import_xlsx(_export(tmp_path / "log.xlsx"), path)
    assert set(rows.columns) == set(skischema.BOOKING_COLUMNS) - set(ski_bookings.OPTIONAL)
    raw = tmp_path / "raw"
    raw.mkdir()
    rows.to_csv(raw / C.SKI_BOOKINGS_FILE, index=False)
    reader, _ = ski_bookings.get_reader("real", raw)
    assert reader.fields == frozenset() and list(reader.rows().columns) == list(skischema.BOOKING_COLUMNS)
    # Without a record Id, each line is its own booking: the group's two participant rows stay two.
    assert len(rows) == 6 and rows["booking_key"].is_unique


@pytest.mark.parametrize("columns, words", [
    ('participant = "Participant Name"\nmedical = "Medical Notes"', "isn't a column Roundup reads"),
    ('discipline = "Support Needs"', "looks sensitive"),
    ('participant = "Contact: Mailing Address"', "looks sensitive"),
    ('equipment = "Participant Weight"', "looks sensitive"),
])
def test_the_mapping_refuses_a_sensitive_or_unknown_column(tmp_path, columns, words):
    path = tmp_path / "bad.toml"
    path.write_text(f'[ski_bookings]\n[ski_bookings.columns]\ndate = "Lesson Date"\nstatus = "Registration Status"\n'
                    f"{columns}\n", encoding="utf-8")
    with pytest.raises(MappingError) as refused:
        ski_bookings.load_bookings_mapping(path)
    assert words in str(refused.value)


def test_the_committed_example_names_placeholders_only():
    example = ski_bookings.load_bookings_mapping(C.SF_MAPPING_EXAMPLE)
    assert example.columns == {}  # nothing mapped: NAC's real headers live in data_private/
    import tomllib
    with open(C.SF_MAPPING_EXAMPLE, "rb") as fh:
        table = tomllib.load(fh)["ski_bookings"]["columns"]
    assert set(table) == set(ski_bookings.KEYS)
    assert all(v.startswith("<") and v.endswith(">") for v in table.values())


def test_an_export_missing_a_mapped_column_is_refused(tmp_path, mapping_file, matching_on):
    wb = openpyxl.Workbook()
    wb.active.append([h for h in HEADERS if h != "Resort"])
    wb.active.append([_id(1), datetime(2026, 12, 8), "AM"])
    wb.save(tmp_path / "short.xlsx")
    with pytest.raises(MappingError) as refused:
        ski_bookings.import_xlsx(tmp_path / "short.xlsx", mapping_file)
    assert "'Resort'" in str(refused.value)


# ---------------------------------------------------------------------------
# import_schedule ski-bookings: counts only, a dated copy, nothing while off
# ---------------------------------------------------------------------------
def test_import_ski_bookings_prints_counts_only_and_keeps_a_dated_copy(tmp_path, mapping_file, matching_on, capsys,
                                                                       caplog):
    caplog.set_level(logging.DEBUG)
    raw = tmp_path / "raw"
    import_schedule.main(["ski-bookings", str(_export(tmp_path / "log.xlsx")), "--raw-dir", str(raw),
                          "--mapping", str(mapping_file)])
    out = capsys.readouterr().out
    assert "5 bookings on 3 days (2 groups)" in out and "Registered" in out
    written = (raw / C.SKI_BOOKINGS_FILE).read_text(encoding="utf-8")
    [copy] = list((raw / "snapshots" / "ski_bookings").glob("*.csv"))
    kept = copy.read_text(encoding="utf-8")
    for text in (out, caplog.text):
        assert [w for w in NEVER + ["T.A.", "Q.C.", "bi-ski", "Bi-Ski", _id(1)] if w in text] == []
    for text in (written, kept):
        assert [w for w in NEVER if w in text] == []
    assert kept.splitlines()[0].startswith(skischema.TAKEN_AT + ",")


def test_import_ski_bookings_writes_nothing_while_matching_is_off(tmp_path, mapping_file, monkeypatch, capsys):
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", False)
    raw = tmp_path / "raw"
    with pytest.raises(SystemExit) as stop:
        import_schedule.main(["ski-bookings", str(_export(tmp_path / "log.xlsx")), "--raw-dir", str(raw),
                              "--mapping", str(mapping_file)])
    assert str(stop.value) == "Lesson-by-lesson matching is off on this computer. Nothing was imported."
    assert not raw.exists() or list(raw.rglob("*")) == []
    assert [w for w in NEVER if w in capsys.readouterr().out] == []


def test_counts_name_known_statuses_and_call_the_rest_other():
    frame = pd.DataFrame([{"date": "2026-12-08", "status": "Registered", "group": ""},
                          {"date": "2026-12-08", "status": "Cancelled - Weather", "group": ""},
                          {"date": "2026-12-09", "status": "Something invented", "group": "1"}])
    assert ski_bookings.counts(frame) == "3 bookings on 2 days (1 group) · 1 Cancelled, 1 Registered, 1 other"
    assert ski_bookings.counts(pd.DataFrame()) == "0 bookings"
