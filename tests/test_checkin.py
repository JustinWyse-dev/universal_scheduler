"""Front-desk check-in's pure rules (roundup/checkin.py): who may check people in, lesson keys that survive a swap of
instructor, participant places, the current marks, a tap's payload, and the sheet's desk highlight read as no fill.
Invented people and lessons only."""
from __future__ import annotations

import json
import re

import openpyxl
import pandas as pd
import pytest
from openpyxl.styles import PatternFill

from roundup import checkin, skischema, store
from roundup import config as C
from roundup.sources import ski

from .conftest import person, staff_df

SKI = checkin.PROGRAM_SKI
KEY = re.compile(r"ci:[0-9a-f]{16}")


# ---------------------------------------------------------------------------
# Who may check people in
# ---------------------------------------------------------------------------
def crew() -> pd.DataFrame:
    return staff_df(person("ash-ridge", department=SKI), person("bay-cedar", department="Recreation"),
                    person("dee-fern", role="volunteer", hourly=False, department=SKI))


def test_own_department_is_the_staff_list_department_of_a_non_volunteer():
    staff = crew()
    assert checkin.own_department(staff, "ash-ridge") == SKI
    assert checkin.own_department(staff, "bay-cedar") == "Recreation"
    assert checkin.own_department(staff, "dee-fern") == ""  # a ski volunteer never checks anyone in
    assert checkin.own_department(staff, "nobody-here") == ""
    assert checkin.own_department(staff, "") == ""
    assert checkin.own_department(pd.DataFrame(), "ash-ridge") == ""


@pytest.mark.parametrize("role", [*store.RIGHTS, C.DISPLAY_ROLE])
def test_who_may_check_in(role):
    may = checkin.may_check_in
    if role == "Staff member":
        assert may(role, own_department=SKI)
        assert not may(role, own_department="Recreation") and not may(role) and not may(role, own_department="")
    elif role == "Program manager":
        assert may(role, mine=()) and may(role, mine=[SKI, "Recreation"])
        assert not may(role, mine=["Recreation"])
    elif role == "Leadership":
        assert may(role)
    else:  # Volunteer, Volunteer team, Lodge & operations, Group reservations, the TV display
        assert not may(role, own_department=SKI) and not may(role, mine=())
    # Only ski is built.
    assert not may(role, "Equestrian", mine=(), own_department="Equestrian")


def test_every_role_that_may_check_in_has_the_right():
    allowed = {r for r in [*store.RIGHTS, C.DISPLAY_ROLE]
               if checkin.may_check_in(r, mine=(), own_department=SKI)}
    assert allowed == {"Leadership", "Program manager", "Staff member"}
    assert {r for r in store.RIGHTS if store.can(r, "check_in")} == allowed
    assert store.TABLE_RIGHT["check_ins"] == "check_in"


# ---------------------------------------------------------------------------
# Lesson keys
# ---------------------------------------------------------------------------
def _row(half, title, instructor, initials="", kind="lesson", day="2026-12-09") -> dict:
    row = {c: "" for c in skischema.SHEET_COLUMNS}
    row.update(date=day, half=half, kind=kind, title=title, instructor=instructor, initials=initials,
               location="Sample Mountain Center", status="confirmed")
    return row


def _sheet(*rows: dict) -> pd.DataFrame:
    """Rows as data.Snapshot.ski_rows has them: the sheet's columns plus each row's event_id."""
    df = pd.DataFrame(list(rows), columns=list(skischema.SHEET_COLUMNS))
    _, ids = ski.events_from_rows(df, row_ids=True)
    return df.assign(event_id=ids)


def _key_of(df: pd.DataFrame, i: int) -> str:
    return checkin.lesson_keys(df)[df.iloc[i]["event_id"]]


def test_a_lesson_keeps_its_key_when_its_instructor_changes():
    before = _sheet(_row("AM", "Ski lesson · Q.R.", "Ash Ridge", "Q.R."),
                    _row("PM", "Snowboard lesson · S.T.", "Bay Cedar", "S.T."))
    after = _sheet(_row("AM", "Ski lesson · Q.R.", "Cole Drift", "Q.R."),
                   _row("PM", "Snowboard lesson · S.T.", "Bay Cedar", "S.T."))
    assert before.iloc[0]["event_id"] != after.iloc[0]["event_id"]  # the sheet's own id hashes the instructor in
    assert _key_of(before, 0) == _key_of(after, 0)
    assert _key_of(before, 1) == _key_of(after, 1)


def test_another_lesson_added_moves_no_key():
    before = _sheet(_row("AM", "Ski lesson · Q.R.", "Ash Ridge", "Q.R."))
    after = _sheet(_row("PM", "Ski lesson · Q.R.", "Bay Cedar", "Q.R."),  # same title, the other half
                   _row("AM", "Ski lesson · U.V.", "Bay Cedar", "U.V."),  # same half, another title
                   _row("AM", "Ski lesson · Q.R.", "Ash Ridge", "Q.R."))
    assert _key_of(before, 0) == _key_of(after, 2)
    assert len(set(checkin.lesson_keys(after).values())) == 3


def test_two_lessons_with_the_same_half_and_title_get_different_keys():
    df = _sheet(_row("AM", "Ski lesson", "Ash Ridge"), _row("AM", "Ski lesson", "Bay Cedar"))
    keys = checkin.lesson_keys(df)
    assert len(keys) == 2 and len(set(keys.values())) == 2
    # The first keeps its key whoever teaches the second.
    again = _sheet(_row("AM", "Ski lesson", "Ash Ridge"), _row("AM", "Ski lesson", "Cole Drift"))
    assert _key_of(df, 0) == _key_of(again, 0) and _key_of(df, 1) == _key_of(again, 1)


def test_keys_are_short_hashes_with_no_initials():
    df = _sheet(_row("AM", "Ski lesson · Q.R.", "Ash Ridge", "Q.R."), _row("PM", "Ski lesson · Q.R.", "", "Q.R."))
    keys = checkin.lesson_keys(df)
    assert keys and all(KEY.fullmatch(k) for k in keys.values())
    assert not any("Q.R." in k or "Q" in k.removeprefix("ci:") for k in keys.values())


def test_no_rows_no_keys():
    assert checkin.lesson_keys(pd.DataFrame()) == {}
    assert checkin.lesson_keys(pd.DataFrame({"date": ["2026-12-09"], "half": ["AM"]})) == {}
    rows = pd.DataFrame([{"date": "2026-12-09", "half": "AM", "title": "Ski lesson", "event_id": ""}])
    assert checkin.lesson_keys(rows) == {}


# ---------------------------------------------------------------------------
# Participant places and the current marks
# ---------------------------------------------------------------------------
def test_slots():
    assert checkin.slots("A.B. & C.D.") == ["A.B.", "C.D."]
    assert checkin.slots("Q.R.") == ["Q.R."]
    assert checkin.slots("") == [] and checkin.slots(float("nan")) == [] and checkin.slots(None) == []


def _marks_rows(*rows) -> pd.DataFrame:
    return pd.DataFrame([{"id": i, "kind": k, "lesson_key": l, "slot": s, "state": st, "at": at}
                         for i, k, l, s, st, at in rows])


def test_the_newest_mark_wins():
    lesson = "ci:" + "a" * 16
    rows = _marks_rows(
        (3, checkin.INSTRUCTOR, "", "ash-ridge", checkin.IN, "2026-12-09T09:10:00"),
        (1, checkin.INSTRUCTOR, "", "ash-ridge", checkin.IN, "2026-12-09T09:00:00"),
        (2, checkin.INSTRUCTOR, "", "ash-ridge", checkin.OUT, "2026-12-09T09:05:00"),
        (4, checkin.PARTICIPANT, lesson, "1", checkin.IN, "2026-12-09T09:02:00"),
        (5, checkin.PARTICIPANT, lesson, "1", checkin.OUT, "2026-12-09T09:03:00"),
        (6, checkin.PARTICIPANT, lesson, "2", checkin.IN, "2026-12-09T09:04:00"))
    assert checkin.marks(rows) == {
        (checkin.INSTRUCTOR, "", "ash-ridge"): pd.Timestamp("2026-12-09 09:10"),
        (checkin.PARTICIPANT, lesson, "2"): pd.Timestamp("2026-12-09 09:04")}
    assert checkin.marks(pd.DataFrame()) == {}
    assert checkin.read(None, pd.Timestamp("2026-12-09").date()) == {}


# ---------------------------------------------------------------------------
# A tap's payload
# ---------------------------------------------------------------------------
def test_a_payload_round_trips():
    lesson = "ci:" + "0123456789abcdef"
    for args in ((checkin.INSTRUCTOR, "", "ash-ridge", checkin.IN), (checkin.PARTICIPANT, lesson, "2", checkin.OUT)):
        raw = checkin.payload(*args)
        assert " " not in raw and json.loads(raw)["to"] == args[3]
        assert checkin.parse_payload(raw) == dict(zip(("kind", "lesson_key", "slot", "to"), args))


@pytest.mark.parametrize("raw", [
    None, "", "not json", "[1, 2]", "42", json.dumps("text"),
    json.dumps({"k": "volunteer", "l": "", "s": "ash-ridge", "to": "in"}),
    json.dumps({"k": "instructor", "l": "", "s": "ash-ridge", "to": "maybe"}),
    json.dumps({"k": "instructor", "l": "ci:" + "a" * 16, "s": "ash-ridge", "to": "in"}),
    json.dumps({"k": "instructor", "l": "", "s": "", "to": "in"}),
    json.dumps({"k": "instructor", "l": "", "s": "x" * 41, "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:short", "s": "1", "to": "in"}),
    json.dumps({"k": "participant", "l": "ski:" + "a" * 16, "s": "1", "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "A" * 16, "s": "1", "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "a" * 16, "s": "0", "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "a" * 16, "s": "10", "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "a" * 16, "s": "A.B.", "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "a" * 16, "s": 1, "to": "in"}),
    json.dumps({"k": "participant", "l": "ci:" + "a" * 16, "to": "in"}),
])
def test_a_malformed_payload_is_refused(raw):
    assert checkin.parse_payload(raw) is None


# ---------------------------------------------------------------------------
# The sheet's desk highlight is never a check-in
# ---------------------------------------------------------------------------
def test_the_desk_highlight_reads_as_no_fill(monkeypatch):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"].fill = PatternFill(fill_type="solid", start_color="FFFFFF00", end_color="FFFFFF00")
    ws["A2"].fill = PatternFill(fill_type="solid", start_color="00FFFF00", end_color="00FFFF00")  # another alpha
    ws["A3"].fill = PatternFill(fill_type="solid", start_color="FFF4CCCC", end_color="FFF4CCCC")
    assert ski.fill_of(ws["A1"]) == "needs_volunteer"  # with no desk fill set, yellow still means what it did
    monkeypatch.setattr(C, "SKI_DESK_FILLS", ("FFFFFF00",))
    assert ski.fill_of(ws["A1"]) == "" and ski.fill_of(ws["A2"]) == ""
    assert ski.fill_of(ws["A3"]) == "offered"
