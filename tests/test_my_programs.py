"""My programs: a program manager picks their programs once and every page opens on them.

The choice lives in the address (?as=manager&programs=rec,equestrian), so a bookmark or a shared link opens
the same view. Invented data only (sample mode).
"""
from __future__ import annotations

import pandas as pd

from roundup import config as C
from roundup import ui
from tests.test_pages import errors, run_page


def test_programs_come_from_the_address_by_their_calendar_names():
    assert ui.programs_from_slugs("rec,equestrian") == ["Recreation", "Equestrian"]
    assert ui.programs_from_slugs(" Rec , rec ,nope") == ["Recreation"]  # case, spaces, repeats, unknowns
    assert ui.programs_from_slugs("") == []
    # Every program has a name for the address, and it comes back as the same program.
    for dept, slug in C.DEPARTMENT_CALENDARS.items():
        assert ui.programs_from_slugs(slug) == [dept]


def test_programs_read_as_a_short_phrase():
    assert ui.programs_phrase(["Recreation"]) == "Recreation"
    assert ui.programs_phrase(["Recreation", "Equestrian"]) == "Recreation and Equestrian"
    assert ui.programs_phrase(["Recreation", "Equestrian", "Adventure", "Lodge"]) == \
        "Recreation, Equestrian and 2 more"
    assert ui.programs_phrase([]) == ""


def test_a_manager_with_two_programs_sees_both_and_only_theirs():
    view = ui.View(role="Program manager", departments=["Recreation", "Equestrian"])
    assert view.programs == ["Recreation", "Equestrian"]
    assert view.label == "Program manager · Recreation and Equestrian"
    events = pd.DataFrame({"event_id": ["a", "b", "c"], "department": ["Recreation", "Equestrian", "Adventure"],
                           "staff": [[], [], []]})
    staff = pd.DataFrame({"staff_id": ["s1"], "department": ["Adventure"], "name": ["Pat Example"]})
    assert list(view.scope(events, staff)["event_id"]) == ["a", "b"]
    # Programs mean nothing to another role.
    assert ui.View(role="Leadership", departments=["Recreation"]).programs == []


def test_my_programs_open_from_a_shared_link_and_follow_to_another_page(monkeypatch):
    at = run_page(monkeypatch, "needs", query={"as": "manager", "programs": "rec,equestrian"})
    assert errors(at) == []
    assert at.session_state["view_role"] == "Program manager"
    assert at.session_state[ui.MY_PROGRAMS_KEY] == ["Recreation", "Equestrian"]
    # The page's program filter opens on My programs.
    assert at.selectbox(key="needs_dept").value == ui.MY_PROGRAMS
    # The address keeps both, so the next page (or a bookmark) opens the same way.
    assert at.query_params["programs"] == ["rec,equestrian"] or at.query_params["programs"] == "rec,equestrian"
