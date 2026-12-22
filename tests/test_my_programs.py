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


# ---------------------------------------------------------------------------
# Remembered between visits (roundup/prefs.py): a cookie in the browser, keys only
# ---------------------------------------------------------------------------
def test_the_remembered_view_holds_keys_only():
    from roundup import prefs
    value = prefs.dump("manager", ["rec", "equestrian"])
    assert value == "as-manager.programs-rec_equestrian"
    assert prefs.parse(value) == prefs.Remembered("manager", ("rec", "equestrian"))
    assert prefs.parse(prefs.dump("", [])) == prefs.Remembered("", ())  # My programs left empty: every program
    assert prefs.parse("") == prefs.Remembered() and prefs.parse("as-Pat Example.programs-nope") == prefs.Remembered()
    # No name or staff id can get in: a role and programs are keys from fixed lists.
    assert prefs.dump("Pat Example", ["pat-ember"]) == ""
    # What a view keeps: the role's key and a program manager's programs, never whom a planner viewed as.
    pm = ui.View(role="Program manager", departments=["Recreation", "Equestrian"])
    assert ui.view_cookie(pm, prefs.Remembered()) == "as-manager.programs-rec_equestrian"
    staff = ui.View(role="Staff member", staff_id="pat-ember", staff_name="Pat Example")
    assert ui.view_cookie(staff, prefs.parse("as-manager.programs-rec")) == "as-staff.programs-rec"
    # Not the TV board's display role; and with sign-in on, My programs only (the role comes from the sign-in).
    assert ui.view_cookie(ui.View(role=C.DISPLAY_ROLE), prefs.parse("as-leadership")) == "as-leadership"
    assert ui.view_cookie(pm, prefs.parse("as-leadership"), signed_in=True) == "programs-rec_equestrian"
    assert prefs.cookie_js("as-staff").startswith("document.cookie = 'rb_view=as-staff; max-age=")


def _saved(at) -> list[str]:
    from roundup import prefs
    return [str(h.value) for h in at.html if f"{prefs.COOKIE}=" in str(h.value)]


def test_a_new_visit_opens_as_this_browser_left_it(monkeypatch):
    from roundup import prefs
    monkeypatch.setattr(ui, "_cookie", lambda name: "as-manager.programs-equestrian" if name == prefs.COOKIE else "")
    at = run_page(monkeypatch, "needs")
    assert errors(at) == []
    assert at.session_state["view_role"] == "Program manager"
    assert at.session_state[ui.MY_PROGRAMS_KEY] == ["Equestrian"]
    assert _saved(at) == []  # nothing changed: nothing to save
    # The address still wins: a shared link opens as it says, and that is what the browser keeps next.
    at = run_page(monkeypatch, "needs", query={"as": "staff"})
    assert errors(at) == [] and at.session_state["view_role"] == "Staff member"
    assert at.session_state[ui.PREFS_SAVED] == "as-staff.programs-equestrian"


def test_a_change_is_saved_in_the_browser_once(monkeypatch):
    monkeypatch.setattr(ui, "_cookie", lambda name: "")
    at = run_page(monkeypatch, "needs", query={"as": "manager", "programs": "rec"})
    assert errors(at) == []
    [script] = _saved(at)
    assert "rb_view=as-manager.programs-rec;" in script
    at.run()
    assert errors(at) == [] and _saved(at) == []  # once, not on every run
