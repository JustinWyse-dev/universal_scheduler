"""Program managers' privacy settings for staff names on Home (owner answer 3, Dec 22, 2026): the store table
privacy_settings, the "privacy" right, Store.set_privacy, the planning frame privacy.settings_of reads, and Staff &
hours' "What your staff see". An older store file opens with the table: tests/test_store_rights.py.

Invented data only: an empty in-memory store, a real-mode store in a temporary folder (never data/raw/), and the
committed sample with data/raw/ pointed at an empty folder."""
from __future__ import annotations

from datetime import datetime

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, planning, privacy, store, ui
from roundup.store import NotAllowed, Store
from roundup.views import staff as staff_page

from .test_pages import RUNNER, errors

PM, LEAD, STAFF, VOL = "Program manager", "Leadership", "Staff member", "Volunteer"
VT, LODGE, GROUPS = "Volunteer team", "Lodge & operations", "Group reservations"
REC, EQU = "Recreation", "Equestrian"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning inside the sample's weeks


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def active(db: Store):
    rows = db.rows("privacy_settings")
    return rows[rows["status"] == "active"]


# ---------------------------------------------------------------------------
# (a) Who may change a program's settings, in the store itself
# ---------------------------------------------------------------------------
def test_only_program_managers_and_leadership_have_the_right():
    assert {role for role, rights in store.RIGHTS.items() if "privacy" in rights} == {PM, LEAD}
    assert store.TABLE_RIGHT["privacy_settings"] == "privacy"


@pytest.mark.parametrize("role, mine, dept, allowed", [
    (PM, [REC], REC, True),            # inside My programs
    (PM, [REC], EQU, False),           # outside them
    (PM, [REC, EQU], EQU, True),
    (PM, [], EQU, True),               # none picked: any program
    (LEAD, [], REC, True),
    (LEAD, [EQU], REC, True),          # Leadership: any program, whatever is picked
    (STAFF, [REC], REC, False),
    (VOL, [], REC, False),
    (VT, [], REC, False),
    (LODGE, [], REC, False),
    (GROUPS, [], REC, False),
])
def test_who_may_set_a_programs_privacy(role, mine, dept, allowed):
    db = fresh()
    before = (db.version(), len(db.rows("audit_log")))
    if allowed:
        db.set_privacy(role, dept, "coworkers", False, mine=mine)
        assert privacy.settings_of(planning.Plans.from_store(db), dept)["coworkers"] is False
        return
    with pytest.raises(NotAllowed, match=f"^Only a program manager for {dept} or Leadership can change this.$"):
        db.set_privacy(role, dept, "coworkers", False, mine=mine)
    assert (db.version(), len(db.rows("audit_log"))) == before and db.rows("privacy_settings").empty


# ---------------------------------------------------------------------------
# (b) An unknown setting; a second set replaces the first
# ---------------------------------------------------------------------------
def test_an_unknown_setting_is_refused_and_writes_nothing():
    db = fresh()
    with pytest.raises(ValueError):
        db.set_privacy(PM, REC, "hours", False)
    assert db.rows("privacy_settings").empty and db.rows("audit_log").empty


def test_a_second_set_replaces_the_first_and_the_log_names_no_person():
    db = fresh()
    first = db.set_privacy(PM, REC, "coworkers", False, mine=[REC])
    second = db.set_privacy(LEAD, REC, "coworkers", True)
    db.set_privacy(PM, EQU, "coworkers", False)  # another program keeps its own row
    rows = db.rows("privacy_settings").set_index("id")
    assert rows.loc[first, "status"] == "replaced" and rows.loc[second, "status"] == "active"
    now = active(db)
    assert len(now[(now["department"] == REC) & (now["setting"] == "coworkers")]) == 1
    assert int(rows.loc[second, "value"]) == 1 and rows.loc[second, "changed_by_role"] == LEAD
    assert set(store.columns("privacy_settings")) == {"id", *privacy.COLUMNS}  # no name, no note, no reason
    log = db.rows("audit_log")
    assert list(log["table_name"]) == ["privacy_settings"] * 3  # one line each
    assert log.iloc[0]["summary"] == "Staff see who else is working in the program today, Recreation: off"
    assert log.iloc[1]["summary"] == "Staff see who else is working in the program today, Recreation: on"


# ---------------------------------------------------------------------------
# (c) The planning frame follows the store, and so does the fingerprint
# ---------------------------------------------------------------------------
def test_the_settings_follow_the_store_and_the_fingerprint_moves():
    db = fresh()
    assert "privacy_settings" in planning.FRAMES
    assert privacy.settings_of(planning.Plans.from_store(db), REC) == privacy.DEFAULTS  # both on
    before = db.fingerprint()
    db.set_privacy(PM, REC, "shift_partners", False)
    assert db.fingerprint() != before
    plans = planning.Plans.from_store(db)
    assert privacy.settings_of(plans, REC) == {"coworkers": True, "shift_partners": False}
    assert privacy.settings_of(plans, EQU) == privacy.DEFAULTS
    assert not plans.empty
    db.set_privacy(PM, REC, "shift_partners", True)
    assert privacy.settings_of(planning.Plans.from_store(db), REC) == privacy.DEFAULTS


# ---------------------------------------------------------------------------
# (e) Staff & hours: "What your staff see"
# ---------------------------------------------------------------------------
@pytest.fixture
def run(monkeypatch, tmp_path):
    """Staff & hours as a "View as" role, on the invented sample (data/raw/ an empty folder), at NOW."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: NOW.date())

    def go(role, programs=None):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", "staff")
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.session_state["view_role"] = role
        if programs is not None:
            at.session_state[ui.MY_PROGRAMS_KEY] = programs
        at.session_state[staff_page.TAB_KEY] = staff_page.TABS[1]  # What your staff see is its own tab
        at.run()
        assert errors(at) == []
        return at
    return go


def _headings(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _db(at) -> Store:
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def test_a_program_manager_turns_a_setting_off_on_staff_and_hours(run):
    at = run(PM, [REC])
    assert "What your staff see" in _headings(at)
    assert at.selectbox(key="privacy_program").options == [REC]  # My programs only: the store refuses the rest
    toggles = [t for t in at.toggle if t.key and t.key.startswith("privacy_")]
    assert [t.label for t in toggles] == list(privacy.SETTINGS.values())
    assert all(t.value for t in toggles)  # both on
    assert "On: names show. Off: counted instead, as in 3 others working in Recreation today." in toggles[0].help
    captions = " ".join(c.value for c in at.caption)
    assert privacy.REACH in captions and "never shown to staff" in captions
    toggles[0].set_value(False).run()
    assert errors(at) == []
    db = _db(at)
    [row] = active(db).to_dict("records")
    assert (row["department"], row["setting"], int(row["value"]), row["changed_by_role"]) == (
        REC, "coworkers", 0, PM)
    shown = _headings(at)
    assert "Saved: Recreation staff no longer see who else is working today." in shown
    assert not at.toast  # a quiet line in place, never a toast
    again = at.toggle(key="privacy_Recreation_coworkers")
    assert again.value is False  # read back from the store
    assert at.toggle(key="privacy_Recreation_shift_partners").value is True


def test_leadership_picks_any_program(run):
    at = run(LEAD, [EQU])  # Leadership has no My programs (ui.View.programs): every program
    options = at.selectbox(key="privacy_program").options
    assert REC in options and EQU in options and C.UNASSIGNED not in options


def test_a_program_manager_with_none_picked_picks_any_program(run):
    options = run(PM, []).selectbox(key="privacy_program").options
    assert REC in options and EQU in options and C.UNASSIGNED not in options


@pytest.mark.parametrize("role", [STAFF, GROUPS, VOL, VT])
def test_roles_without_the_right_see_none_of_it(run, role):
    at = run(role)
    assert "What your staff see" not in _headings(at)
    assert not [t for t in at.toggle if t.key and t.key.startswith("privacy_")]
    assert not [s for s in at.selectbox if s.key == "privacy_program"]

