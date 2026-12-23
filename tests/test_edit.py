"""Change this booking, without a browser: which fields change where (Roundup, a Salesforce change request, or
text another system owns), the rows a change saves (a move, swaps, adds, take-offs and a volunteer count), how the
schedule reads them (planning.merge), the buttons a change gets, the store's one transaction and its rights, and
Details' times kept whole on a narrow line. Invented data only."""
from __future__ import annotations

import pandas as pd
import pytest

from roundup import config as C
from roundup import planning, ui
from roundup.store import NotAllowed, Store
from roundup.views import edit

from .conftest import WED, ev, events, person, staff_df

PM, LEAD, STAFF, VOL, VOLTEAM = "Program manager", "Leadership", "Staff member", "Volunteer", "Volunteer team"


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def _plans(**frames) -> planning.Plans:
    return planning.Plans(**{k: pd.DataFrame(v) for k, v in frames.items()})


# ---------------------------------------------------------------------------
# What may change, and where
# ---------------------------------------------------------------------------
def test_an_outlook_booking_changes_every_field_in_roundup():
    modes = edit.fields_for(ev(event_id="o1"))
    assert set(modes) == set(edit.FIELDS) and set(modes.values()) == {edit.EDITS}


def test_salesforce_owns_a_portal_offerings_time_and_place():
    modes = edit.fields_for(ev(event_id="p1", source="portal", event_type="class"))
    assert modes["when"] == modes["where"] == modes["vehicles"] == modes["volunteers"] == edit.TEXT
    assert modes["staff"] in (edit.REQUEST, edit.TEXT) and modes["equipment"] in (edit.REQUEST, edit.TEXT)
    assert edit.EDITS not in modes.values()  # Roundup never changes what Salesforce owns


def test_a_lodge_stay_and_an_all_day_booking_keep_their_time():
    assert edit.fields_for(ev(event_id="l1", source="lodge"))["when"] == edit.TEXT
    assert edit.fields_for(ev(event_id="a1", all_day=True))["when"] == edit.TEXT
    assert edit.fields_for(ev(event_id="a1", all_day=True))["staff"] == edit.EDITS


def test_a_roundup_duty_changes_its_time_place_and_person_only():
    duty = ev("Barn chores", event_id="duty-7", source=planning.SOURCE, event_type="duty")
    assert edit.is_duty(duty)
    modes = edit.fields_for(duty)
    assert modes["when"] == modes["where"] == modes["staff"] == edit.EDITS
    assert modes["vehicles"] == modes["equipment"] == modes["volunteers"] == edit.TEXT
    assert not edit.is_duty(ev(event_id="duty-8"))  # an Outlook id that looks like one isn't


@pytest.mark.parametrize("kw", [{"event_type": "time off"}, {"event_type": "closure"}, {"event_type": "banner"},
                                {"status": "cancelled"}, {"status": "estimate"}])
def test_time_off_a_closure_a_banner_a_cancelled_booking_or_an_estimate_never_change(kw):
    assert not edit.changeable(ev(event_id="x", **kw))


def test_a_booking_that_is_over_never_changes():
    e = ev(event_id="x")
    assert edit.changeable(e) and edit.changeable(e, now=pd.Timestamp(f"{WED} 09:00"))
    assert not edit.changeable(e, now=pd.Timestamp(f"{WED} 14:00"))


def test_participating_is_never_a_field_roundup_changes():
    e = ev(event_id="x")
    assert edit.field_of(e, "When") == "when" and edit.field_of(e, "Where") == "where"
    assert edit.field_of(e, "Teaching") == "staff"
    assert edit.field_of(e, "Participating") == "" and edit.field_of(e, "Notes") == ""


# ---------------------------------------------------------------------------
# The rows a change saves
# ---------------------------------------------------------------------------
def test_one_off_and_one_on_is_a_swap_one_more_on_an_add_one_more_off_a_take_off():
    assert edit.list_rows("e", "staff", ["pat"], ["sam"]) == [
        {"event_id": "e", "kind": "staff", "value": "sam", "replaces": "pat"}]
    assert edit.list_rows("e", "room", ["MPR2"], ["MPR2", "MPR3"]) == [
        {"event_id": "e", "kind": "room", "value": "MPR3", "replaces": ""}]
    assert edit.list_rows("e", "vehicle", ["V12", "B05"], []) == [
        {"event_id": "e", "kind": "vehicle_off", "value": "V12", "replaces": ""},
        {"event_id": "e", "kind": "vehicle_off", "value": "B05", "replaces": ""}]
    assert edit.list_rows("e", "staff", ["pat", "sam"], ["ash"]) == [
        {"event_id": "e", "kind": "staff", "value": "ash", "replaces": "pat"},
        {"event_id": "e", "kind": "staff_off", "value": "sam", "replaces": ""}]
    assert edit.list_rows("e", "staff", ["pat"], ["pat"]) == []


class _Ctx:
    """Just what rows_for reads: who is a volunteer."""
    volunteer_ids = {"vol-1"}


def test_rows_for_a_move_a_volunteer_count_and_an_unchanged_field():
    e = ev(event_id="g1", staff=["pat", "vol-1"], notes="Interns/Volunteer: 2 needed")
    start, end = pd.Timestamp(f"{WED} 15:00"), pd.Timestamp(f"{WED} 16:15")
    rows = edit.rows_for(_Ctx(), e, {"when": (start, end), "volunteers": 3, "staff": ["pat"]})
    assert [r["kind"] for r in rows] == [planning.MOVE, planning.VOLUNTEERS_NEEDED]
    assert planning.span_of(rows[0]["value"]) == (start, end)
    assert planning.span_of(rows[0]["replaces"]) == (pd.Timestamp(e["start"]), pd.Timestamp(e["end"]))
    assert rows[1]["value"] == "3" and rows[1]["replaces"] == "2"
    # The volunteer on it is never in the people list, so leaving them out takes nobody off.
    assert edit.current(_Ctx(), e, "staff") == ["pat"]
    # A time that ends before it starts, or the same time, saves nothing.
    assert edit.rows_for(_Ctx(), e, {"when": (end, start)}) == []
    assert edit.rows_for(_Ctx(), e, {"when": (pd.Timestamp(e["start"]), pd.Timestamp(e["end"]))}) == []


def test_the_new_kinds_are_store_kinds():
    assert set(planning.EDIT_KINDS) <= set(__import__("roundup.store", fromlist=["CHANGE_KINDS"]).CHANGE_KINDS)
    assert planning.off_kind("staff") == "staff_off" and planning.taken_off("staff_off") == "staff"
    assert planning.taken_off("staff") == "" and planning.taken_off(planning.VOLUNTEERS_NEEDED) == ""


# ---------------------------------------------------------------------------
# How the schedule reads them
# ---------------------------------------------------------------------------
def test_a_take_off_leaves_the_booking_without_them_and_marks_it():
    df = events(ev(event_id="g", staff=["pat", "sam"], rooms=["MPR2"], staff_assigned=2))
    plans = _plans(assignments=[
        {"id": 1, "event_id": "g", "kind": "staff_off", "value": "sam", "replaces": "", "status": "published"},
        {"id": 2, "event_id": "g", "kind": "room_off", "value": "MPR2", "replaces": "", "status": "draft"}])
    out = planning.merge(df, plans, staff_df(person("pat"), person("sam"))).set_index("event_id").loc["g"]
    assert out["staff"] == ["pat"] and out["rooms"] == [] and out["staff_assigned"] == 1
    assert planning.is_changed(out) and planning.is_draft(out)
    # Published only (a role that can't publish): the draft take-off isn't there.
    pub = planning.merge(df, plans.published_only()).set_index("event_id").loc["g"]
    assert pub["rooms"] == ["MPR2"] and pub["staff"] == ["pat"]


def test_taking_off_someone_not_on_it_changes_nothing():
    df = events(ev(event_id="g", staff=["pat"]))
    plans = _plans(assignments=[
        {"id": 1, "event_id": "g", "kind": "staff_off", "value": "sam", "replaces": "", "status": "published"}])
    out = planning.merge(df, plans).set_index("event_id").loc["g"]
    assert out["staff"] == ["pat"] and not planning.is_changed(out)


def test_a_volunteer_count_rewrites_the_note_line_it_is_read_from():
    df = events(ev(event_id="g", notes="Staff: Pat | Interns/Volunteer: Sam, 2 needed"),
                ev(event_id="h", notes=""))
    plans = _plans(assignments=[
        {"id": 1, "event_id": "g", "kind": "volunteers_needed", "value": "4", "replaces": "2", "status": "published"},
        {"id": 2, "event_id": "h", "kind": "volunteers_needed", "value": "1", "replaces": "0", "status": "published"}])
    out = planning.merge(df, plans).set_index("event_id")
    assert edit.volunteers_needed(out.loc["g"]) == 4 and "Sam" in out.loc["g", "notes"]
    assert out.loc["g", "notes"].startswith("Staff: Pat | ")
    assert edit.volunteers_needed(out.loc["h"]) == 1


def test_with_volunteers_needed_changes_adds_and_drops_the_line():
    assert planning.with_volunteers_needed("Interns/Volunteer: 2 needed", 3) == "Interns/Volunteer: 3 needed"
    assert planning.with_volunteers_needed("Lesson Time: 1 PM", 2) == \
        "Lesson Time: 1 PM | Interns/Volunteer: 2 volunteers needed"
    assert planning.with_volunteers_needed("Lesson Time: 1 PM | Interns/Volunteer: 1 needed", 0) == "Lesson Time: 1 PM"
    assert planning.with_volunteers_needed("Interns/Volunteer: Sam, 1 needed", 0) == "Interns/Volunteer: Sam"
    assert planning.with_volunteers_needed("", 0) == ""


# ---------------------------------------------------------------------------
# The buttons a change gets
# ---------------------------------------------------------------------------
def test_a_change_that_breaks_a_conflict_waits_as_a_draft():
    assert edit.save_choices(True, True, False) == ("publish", "draft")  # a program manager, Leadership
    assert edit.save_choices(True, True, True) == ("draft anyway",)     # never published with a new conflict
    assert edit.save_choices(True, False, False) == ("draft",)
    assert edit.save_choices(False, True, False) == ()


# ---------------------------------------------------------------------------
# The store: one transaction, its rights, the audit log
# ---------------------------------------------------------------------------
def _rows(kind="room", value="MPR3", event_id="g"):
    return [{"event_id": event_id, "kind": planning.MOVE, "value": "2026-12-09T15:00/2026-12-09T16:15",
             "replaces": "2026-12-09T12:45/2026-12-09T14:00"},
            {"event_id": event_id, "kind": kind, "value": value, "replaces": ""}]


@pytest.mark.parametrize("role", [PM, LEAD])
def test_a_change_publishes_every_row_at_once_with_an_audit_line_each(role):
    db = fresh()
    ids = db.change_booking(role, _rows(), "AR - Test Group: Moved; MPR3 added", publish=True)
    got = db.rows("assignments")
    assert len(ids) == 2 and set(got["status"]) == {"published"} and set(got["created_by_role"]) == {role}
    log = db.rows("audit_log", table_name="assignments")
    assert sorted(log["action"]) == ["added", "added", "published", "published"]
    assert all("AR - Test Group" in s for s in log["summary"])


def test_a_draft_change_stays_a_draft():
    db = fresh()
    db.change_booking(PM, _rows(kind="staff_off", value="pat"), "AR - Test Group: Pat taken off")
    assert set(db.rows("assignments")["status"]) == {"draft"}


@pytest.mark.parametrize("role", [STAFF, VOL, VOLTEAM, "Lodge & operations", "Group reservations"])
def test_a_role_that_doesnt_assign_changes_no_booking(role):
    db = fresh()
    with pytest.raises(NotAllowed):
        db.change_booking(role, _rows(), "AR - Test Group: Moved")
    assert db.rows("assignments").empty and db.rows("audit_log").empty


def test_a_volunteer_count_needs_its_own_right_and_publishing_needs_publish(monkeypatch):
    from roundup import store
    db = fresh()
    count = [{"event_id": "g", "kind": "volunteers_needed", "value": "3", "replaces": "2"}]
    monkeypatch.setitem(store.RIGHTS, PM, store.RIGHTS[PM] - {"volunteer_needs"})
    with pytest.raises(NotAllowed):
        db.change_booking(PM, count, "AR - Test Group: 3 volunteers needed")
    monkeypatch.setitem(store.RIGHTS, PM, (store.RIGHTS[PM] | {"volunteer_needs"}) - {"publish"})
    with pytest.raises(NotAllowed):
        db.change_booking(PM, count, "AR - Test Group: 3 volunteers needed", publish=True)
    assert db.rows("assignments").empty


def test_an_unknown_kind_is_refused_before_anything_is_saved():
    db = fresh()
    with pytest.raises(ValueError):
        db.change_booking(PM, [*_rows(), {"event_id": "g", "kind": "status", "value": "cancelled"}], "x")
    assert db.rows("assignments").empty


def test_a_change_that_fails_half_way_leaves_nothing_saved(monkeypatch):
    db = fresh()
    calls = []

    def audit(*a, **k):
        calls.append(a)
        if len(calls) == 2:
            raise RuntimeError("disk full")
    monkeypatch.setattr(db, "_audit", audit)
    before = db.version()
    with pytest.raises(RuntimeError):
        db.change_booking(PM, _rows(), "AR - Test Group: Moved; MPR3 added", publish=True)
    assert db.rows("assignments").empty and db.version() == before


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def test_a_range_of_times_wraps_only_after_its_dash():
    text = ui.keep_times("Wed Dec 23 · 12:45 PM–2:00 PM")
    assert "12:45" + ui.NBSP + "PM–" + ui.ZWSP + "2:00" + ui.NBSP + "PM" in text
    assert ui.NBSP + "·" in text  # no line starts with "·"
    assert "12:45" + ui.NBSP + "PM" in ui._kv([("When", "Wed Dec 23 · 12:45 PM–2:00 PM")])


def test_a_change_says_where_else_to_change_it():
    assert edit.copy_words(ev(event_id="o")) == "Change it in Outlook too."
    assert edit.copy_words(ev(event_id="duty-1", source=planning.SOURCE)) == ""
