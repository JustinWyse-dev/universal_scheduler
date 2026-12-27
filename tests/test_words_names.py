"""Names, not codes (roundup/words.py): every program, resort, vehicle, kind of booking, support level and role in
words, so nobody has to know a code. "DV" reads "Deer Valley", "B05" "Bus 05", "GF shift" "Group facilitator shift",
"AR - Morning Group" "Archery · Morning Group", and the Recreation calendar is "Recreation", never "Rec".

The pages that use it have their own tests: skidays' day lines (tests/test_skidays.py), Ski lessons
(tests/test_ski_instructor.py), both TV boards (tests/test_tv.py, tests/test_ski_tv.py) and Find
(tests/test_search.py). tests/test_words.py scans every page for a code alone.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest

from roundup import calendars, words
from roundup import config as C

from .test_pages import errors

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# a. resorts
def test_a_resort_reads_by_its_name():
    assert words.resort("DV") == "Deer Valley" and words.resort("CY") == "Canyons"
    assert words.resort("PCM") == "Park City Mountain" and words.resort("BR") == "Brighton"
    assert words.offsite("CY") == "Offsite at Canyons" and words.offsite("DV") == "Offsite at Deer Valley"
    assert words.resort("ZZ") == "ZZ"  # a code it doesn't know stays as it is
    assert words.resort("") == words.offsite("") == words.offsite(None) == words.offsite(float("nan")) == ""
    assert words.resort("Deer Valley") == "Deer Valley"  # a name already in words stays


# b. vehicles
def test_a_vehicle_reads_by_its_kind_and_number_or_its_own_name():
    assert words.vehicle("B05") == "Bus 05" and words.vehicle("TR1") == "Trailer 1"
    assert words.vehicle("V03") == "Van 03" and words.vehicle("S2") == "Suburban 2" and words.vehicle("C1") == "Car 1"
    named = pd.DataFrame([{"resource_id": "V09", "name": "Accessible van"}, {"resource_id": "B05", "name": "B05"}])
    assert words.vehicle("V09", named) == "Accessible van"
    assert words.vehicle("B05", named) == "Bus 05"  # a name that is only its id says nothing more
    assert words.vehicle("XYZ") == "XYZ" and words.vehicle("") == ""


# c. kinds of booking
def test_a_kind_of_booking_reads_in_words():
    assert words.kind("GF shift") == "Group facilitator shift" and words.kind("MOD") == "Manager on duty"
    assert words.kind("offering") == "Bookable offering" and words.kind("on call") == "On call"
    assert words.kind("flex") == "Flex instructor" and words.kind("vehicle") == "Vehicle booking"
    assert words.kind("day group") == "Day group" and words.kind("individual lesson") == "Individual lesson"
    assert words.kind("") == ""


# d. titles
def test_a_title_says_its_program_vehicle_and_kind_in_words_and_never_touches_initials():
    assert words.title({"title": "AR - Morning Group", "program_code": "AR"}) == "Archery · Morning Group"
    assert words.title(pd.Series({"title": "AR - Morning Group", "program_code": "AR"})) == "Archery · Morning Group"
    assert words.title({"title": "SOAR · J.S.", "program_code": "SKI"}) == "SOAR · J.S."  # a ski sheet lesson
    assert words.title({"title": "PB - Q.M.", "program_code": "PB"}) == "Pickleball · Q.M."
    assert words.title({"title": "B05- Sample School pickup", "event_type": "vehicle"}) == (
        "Bus 05 · Sample School pickup")
    assert words.title({"title": "GF - Sample Retreat", "event_type": "GF shift"}) == (
        "Group facilitator shift · Sample Retreat")
    assert words.title({"title": "MOD: Dakota", "event_type": "MOD"}) == "Manager on duty · Dakota"
    # Only a title that starts with its own code changes: another organization's name stays as NAC wrote it.
    assert words.title({"title": "PC ALL - Winter Club", "event_type": "camp"}) == "PC ALL - Winter Club"
    assert words.title({"title": "GF - Sample Retreat", "event_type": "meeting"}) == "GF - Sample Retreat"
    assert words.title({"title": "", "program_code": "AR"}) == ""
    # A sheet booking with no program code of its own, whose title starts with one Roundup knows.
    assert words.title({"title": "EAL · Sample Elementary School", "program_code": ""}) == (
        "Equine Assisted Learning · Sample Elementary School")
    assert words.title({"title": "EAL · S.E.S.", "program_code": "SKI"}) == "EAL · S.E.S."  # another program's own


def test_programs_support_levels_and_roles_read_in_words():
    assert words.program("AR") == "Archery" and words.program("NS/SSH") == "Nordic Skiing and Snowshoeing"
    assert words.program("ZZ") == ""
    assert words.support("I") == "Level I · mostly independent" and words.support("Z") == "Z"
    assert words.role("group facilitator") == "Group facilitator" and words.role("instructor") == "Instructor"


def test_words_is_pure_and_imports_readiness_only_inside_its_functions():
    """No Streamlit at the top of words.py, and readiness only inside functions (readiness may import words)."""
    tree = ast.parse((ROOT / "roundup" / "words.py").read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in top for a in n.names} | {n.module or "" for n in top if isinstance(n, ast.ImportFrom)}
    assert not any("streamlit" in n for n in names) and "readiness" not in names
    assert not any(n.module and n.module.startswith("roundup.views") for n in top if isinstance(n, ast.ImportFrom))


# i. Recreation, never Rec
def test_the_recreation_calendar_is_recreation_never_rec():
    assert C.CALENDARS["rec"]["label"] == "Recreation" and C.CALENDAR_FAMILIES["rec"]["label"] == "Recreation"
    assert calendars.label("rec") == "Recreation" and calendars.tag("rec") == "Recreation"
    assert all(c["label"] != "Rec" and c.get("tag") != "Rec" for c in C.CALENDARS.values())


def test_my_calendars_lists_recreation(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from .test_pages import RUNNER
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "calendar")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = "Leadership"
    at.session_state["cal_side"] = True
    at.run()
    assert errors(at) == []
    labels = [c.label for c in at.checkbox]
    assert any(label.startswith("Recreation (") for label in labels), labels
    assert not any(label.startswith("Rec (") for label in labels)
