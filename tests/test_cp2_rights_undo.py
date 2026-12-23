"""Wave 15's repairs from the cp2 review: rights on availability writes and an Undo that takes back only its own row.

- A program manager's write that counts at once (time off added, weekly hours, an answer saved, a decision) stops at
  My programs in the store itself (store.decides_for), whoever calls it. Time off for someone outside My programs is
  asked for instead, waiting for Leadership or their own program manager; Leadership's yes is for anyone (cp2 #3).
- Every Undo checks the row it removes is the one it saved (store.saved_row: booking, kind, value, when it was
  saved), removes nothing otherwise and says so; an id is never given again (AUTOINCREMENT, an older file made
  again with it, every row kept) (cp2 #19).
- Time off asked twice is asked once, an answer sent again replaces the one still waiting, and approved time off
  wins over a copy still waiting (cp2 #23). Lists in Change this booking, My availability and Prepare files have no
  "Select all" (cp2 #33). Planned in Roundup gives no second Undo for a Change this booking save (cp2 #20), and its
  pop-up reads the booking again after Undo (cp2 #21).

Invented people and bookings only; a real-mode store is opened in a temporary folder, never data/raw/."""
from __future__ import annotations

import ast
import sqlite3
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st

from roundup import calendars, data, planning, rules, store, ui
from roundup import config as C
from roundup.store import NotAllowed, Store
from roundup.views import assign, callout, edit, fill, my_schedule

from .conftest import ev, events, person, staff_df

PM, STAFF, LEAD, VOL = "Program manager", "Staff member", "Leadership", "Volunteer"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning
NEXT = date(2027, 1, 4)  # a Monday


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    for k in list(st.session_state):
        del st.session_state[k]


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def crew() -> pd.DataFrame:
    """Two Recreation instructors, one in Equestrian (all invented)."""
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("cy-dune", name="Cy Dune", department="Equestrian"))


def bookings() -> pd.DataFrame:
    return events(ev("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
                     event_id="group"),
                  ev("TB - Open Lesson", start="2026-12-18 10:00", end="2026-12-18 11:00",
                     event_type="individual lesson", staff=[], notes="NOT STAFFED", event_id="open"))


def context(db: Store, role: str = PM, programs=("Recreation",), staff_id: str = "") -> ui.Context:
    staff = crew()
    plans = planning.Plans.from_store(db)
    merged = calendars.assign(planning.merge(bookings(), plans, staff), staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None),
                           resources=pd.DataFrame(columns=["resource_id", "name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, departments=list(programs), staff_id=staff_id), default_day=NOW.date(),
                      store=db, plans=plans)


def written(db: Store) -> tuple[int, int]:
    return db.version(), len(db.rows("audit_log"))


def said(where: str) -> tuple[bool, str]:
    return st.session_state.get(assign.NOTES, {}).get(where)


# ---------------------------------------------------------------------------
# cp2 #3: a program manager's write that counts at once stops at My programs, in the store
# ---------------------------------------------------------------------------
def test_the_store_refuses_a_program_managers_write_for_someone_outside_my_programs():
    db = fresh()
    rec = {"ash-ridge", "bay-cedar"}  # avail.team(crew(), ["Recreation"])
    before = written(db)
    with pytest.raises(NotAllowed, match="^Not in My programs"):  # time off approved at once
        db.propose_availability(PM, "", "cy-dune", "Added", "availability_exceptions", team=rec,
                                day=date(2026, 12, 28), kind="off")
    with pytest.raises(NotAllowed, match="^Not in My programs"):  # a week saved for them
        db.submit_availability(PM, "", "cy-dune", spans=[(0, "08:00", "16:30")], off_days=[], effective_from=NEXT,
                               team=rec)
    with pytest.raises(NotAllowed, match="^Not in My programs"):  # "Nothing has changed" for them
        db.submit_availability(PM, "", "cy-dune", spans=[], off_days=[], effective_from=NEXT, kind="no_change",
                               team=rec)
    assert written(db) == before  # refused before anything was written, the audit log included
    # Asked for instead: it waits for Leadership or their own program manager.
    asked = db.propose_availability(PM, "", "cy-dune", "Asked for", "availability_exceptions", team=rec,
                                    day=date(2026, 12, 28), kind="off", status="proposed")
    assert db.get("availability_exceptions", asked)["status"] == "proposed"
    with pytest.raises(NotAllowed, match="^Not in My programs"):
        db.decide("availability_exceptions", asked, PM, True, "Approved", team=rec)
    db.decide("availability_exceptions", asked, LEAD, True, "Approved")  # Leadership's yes is for anyone
    assert db.get("availability_exceptions", asked)["status"] == "approved"
    # In My programs, or with none picked (team None), it counts at once; so does anything Leadership enters.
    ok = db.propose_availability(PM, "", "bay-cedar", "Added", "availability_exceptions", team=rec,
                                 day=date(2026, 12, 29), kind="off")
    anyone = db.propose_availability(PM, "", "cy-dune", "Added", "availability_exceptions", team=None,
                                     day=date(2026, 12, 30), kind="off")
    lead = db.submit_availability(LEAD, "", "cy-dune", spans=[(1, "08:00", "12:00")], off_days=[],
                                  effective_from=NEXT, team=rec)
    assert {db.get("availability_exceptions", i)["status"] for i in (ok, anyone)} == {"approved"}
    assert db.get("availability_responses", lead)["status"] == "approved"


def test_time_off_for_someone_outside_my_programs_is_asked_for_and_their_hours_are_refused():
    """The repro: a Recreation manager on an Equestrian instructor's schedule. Add time off saves a request waiting
    for approval and says so in one line; weekly hours are refused before anything is written; Someone called out's
    time off is asked for the same way."""
    db = fresh()
    ctx = context(db)
    assert assign.decides(ctx, "bay-cedar") and not assign.decides(ctx, "cy-dune")
    assert assign.time_off_at_once(ctx, "bay-cedar") and not assign.time_off_at_once(ctx, "cy-dune")
    assign._save_time_off(ctx, "cy-dune", "t-off", (date(2026, 12, 28), True, None, None, date(2026, 12, 28)))
    [row] = db.rows("availability_exceptions", staff_id="cy-dune").to_dict("records")
    assert row["status"] == "proposed" and row["proposed_by_role"] == PM
    ok, words = said("t-off")
    assert ok and words == ("Time off asked for: not in My programs, so Leadership or their own program manager "
                            "approves it.")
    # Weekly hours: refused, nothing written.
    before = written(db)
    assign._save_hours(ctx, "cy-dune", "t-h", (["Monday"], datetime(2026, 1, 1, 8).time(),
                                               datetime(2026, 1, 1, 16, 30).time(), NEXT))
    assert written(db) == before and said("t-h") == (False, store.NOT_IN_PROGRAMS)
    assign._save_hours(ctx, "bay-cedar", "t-h2", (["Monday"], datetime(2026, 1, 1, 8).time(),
                                                  datetime(2026, 1, 1, 16, 30).time(), NEXT))
    assert set(db.rows("availability_patterns", staff_id="bay-cedar")["status"]) == {"approved"}
    # Someone called out: "Also ask for time off", waiting too, and said so.
    assert callout.off_label([date(2026, 12, 29)], [], asked=True) == "Also ask for time off for these days"
    assert callout.add_time_off(ctx, "cy-dune", [date(2026, 12, 29), date(2026, 12, 28)]) == 1  # the 28th: asked
    assert set(db.rows("availability_exceptions", staff_id="cy-dune")["status"]) == {"proposed"}
    assert callout.marked_words("Cy D.", 1, off_days=1, outside=True).endswith(
        "Time off asked for: not in My programs, so Leadership or their own program manager approves it.")
    # Leadership adds it at once, for anyone.
    lead = context(db, LEAD, ())
    assert assign.time_off_at_once(lead, "cy-dune")
    assign._save_time_off(lead, "cy-dune", "t-lead", (date(2026, 12, 31), True, None, None, date(2026, 12, 31)))
    assert db.rows("availability_exceptions", staff_id="cy-dune", day="2026-12-31").iloc[0]["status"] == "approved"


def test_pickers_list_my_programs_people_first():
    db = fresh()
    ctx = context(db, programs=("Equestrian",))
    assert list(assign._people(ctx, None)["staff_id"]) == ["cy-dune", "ash-ridge", "bay-cedar"]
    assert list(callout.people_list(ctx)) == ["cy-dune", "ash-ridge", "bay-cedar"]


# ---------------------------------------------------------------------------
# cp2 #23: asked once, replaced while waiting, approved wins
# ---------------------------------------------------------------------------
def test_asking_for_the_same_time_off_twice_asks_once_and_approved_wins():
    db = fresh()
    me = context(db, STAFF, (), staff_id="bay-cedar")
    drawn = (date(2026, 12, 24), True, None, None, date(2026, 12, 24))
    assign._save_time_off(me, "bay-cedar", "t", drawn)
    assign._save_time_off(me, "bay-cedar", "t", drawn)  # the button pressed again
    rows = db.rows("availability_exceptions", staff_id="bay-cedar")
    assert len(rows) == 1
    ok, words = said("t")
    assert not ok and words.startswith("Nothing new to ask for:") and "Thu\u00a0Dec\u00a024 already has time off" in words
    # A part of that day is covered by the whole day; another day in the same ask still goes in.
    assign._save_time_off(me, "bay-cedar", "t", (date(2026, 12, 24), True, None, None, date(2026, 12, 25)))
    assert len(db.rows("availability_exceptions", staff_id="bay-cedar")) == 2
    assert said("t")[1].startswith("Asked: your program manager will approve or decline it.")
    # Approved, then a waiting copy (from before this repair): My schedule says the approved one.
    db.decide("availability_exceptions", int(rows.iloc[0]["id"]), PM, True, "Approved")
    db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Asked again", "availability_exceptions",
                            day=date(2026, 12, 24), kind="off")
    days = my_schedule._time_off_days(context(db, STAFF, (), "bay-cedar"), "bay-cedar", date(2026, 12, 24),
                                      date(2026, 12, 24))
    assert days == {date(2026, 12, 24): "Time off, all day"}


def test_an_answer_sent_again_replaces_the_one_still_waiting():
    db = fresh()
    req = db.add("availability_requests", PM, "Asked", title="Winter", audience="instructors", first_day=NEXT,
                 last_day=date(2027, 1, 10), due_day=date(2026, 12, 30))
    first = db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=[(0, "08:00", "12:00")],
                                   off_days=[date(2027, 1, 5)], effective_from=NEXT, effective_to=date(2027, 1, 10),
                                   request_id=req)
    again = db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=[(0, "08:00", "12:00")],
                                   off_days=[date(2027, 1, 5)], effective_from=NEXT, effective_to=date(2027, 1, 10),
                                   request_id=req)
    assert db.get("availability_responses", first)["status"] == "replaced"
    assert db.get("availability_responses", again)["status"] == "proposed"
    plans = planning.Plans.from_store(db)
    from roundup import avail
    assert avail.to_approve(avail.waiting(plans, crew(), ["Recreation"])) == 1  # asked once
    old = db.get("availability_responses", first)["submission_id"]
    assert set(db.rows("availability_exceptions", submission_id=old)["status"]) == {"replaced"}
    # A regular week from another day, or another person's, is left alone.
    other = db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=[(1, "08:00", "12:00")], off_days=[],
                                   effective_from=date(2027, 2, 1))
    assert db.get("availability_responses", again)["status"] == "proposed"
    assert db.get("availability_responses", other)["status"] == "proposed"


# ---------------------------------------------------------------------------
# cp2 #19: an Undo takes back only the row it saved; ids are never given again
# ---------------------------------------------------------------------------
def _assign(db: Store, event_id: str, who: str, role: str = PM) -> int:
    return db.add("assignments", role, f"{who} on {event_id}", event_id=event_id, kind="staff", value=who,
                  status="published", created_by_role=role)


def _reuse(db: Store, row_id: int, event_id: str, who: str) -> None:
    """What an older store file did: the next row after the top one was removed got its id."""
    db.conn.execute("DELETE FROM assignments WHERE id = ?", (row_id,))
    db.conn.execute("INSERT INTO assignments (id, event_id, kind, value, status, created_by_role, created_at) "
                    "VALUES (?, ?, 'staff', ?, 'published', ?, '2026-12-16T07:00:01')", (row_id, event_id, who, PM))
    db.conn.commit()


def test_ids_are_never_given_again():
    db = fresh()
    a = _assign(db, "group", "bay-cedar")
    db.remove("assignments", a, PM, "Undone")
    b = _assign(db, "open", "ash-ridge")
    assert b > a and all("AUTOINCREMENT" in sql for _, sql in db.conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name != 'sqlite_sequence'"
        " AND name != 'meta'"))


def test_the_store_removes_only_the_row_an_undo_saved():
    db = fresh()
    a = _assign(db, "group", "bay-cedar")
    kept = store.saved_row(db.get("assignments", a))
    assert set(kept) == set(store.UNDO_COLUMNS)
    _reuse(db, a, "open", "ash-ridge")  # someone else's assignment, under the same id
    before = written(db)
    assert db.remove("assignments", a, PM, "Undone: Bay on the group", expect=kept) is False
    assert written(db) == before and db.get("assignments", a)["event_id"] == "open"
    assert db.remove("assignments", a, PM, "Undone", expect=store.saved_row(db.get("assignments", a))) is True
    assert db.get("assignments", a) is None


def test_every_undo_leaves_a_newer_row_alone_and_says_theres_nothing_to_undo():
    db = fresh()
    ctx = context(db)
    # The Assign form's and a best fit's Undo (assign.show_said / undo_assignment).
    got = assign.save_assignment(ctx, {"event_id": "open", "kind": "staff", "value": "bay-cedar", "replaces": ""},
                                 "Bay Cedar on TB - Open Lesson", "Bay C.", "TB - Open Lesson", "k", True)
    rid = got["row_id"]
    undo = st.session_state[assign.UNDO]["k-said"]
    assert undo[0] == rid and store.same_row(db.get("assignments", rid), undo[3])
    _reuse(db, rid, "group", "ash-ridge")
    assert not assign.still_saved(db, rid, undo[3])  # its line has no Undo now (show_said)
    assign.undo_assignment(ctx, *undo[:3], "k-said", undo[3])
    assert db.get("assignments", rid)["event_id"] == "group" and said("k-said") == (False, assign.NOTHING_TO_UNDO)
    # The Assign pop-up's Undo (views/fill.py).
    b = _assign(db, "open", "bay-cedar")
    saved = store.saved_row(db.get("assignments", b))
    _reuse(db, b, "group", "cy-dune")
    fill._undo(ctx, "open", b, "Bay C.", "TB - Open Lesson", saved=saved)
    assert db.get("assignments", b)["value"] == "cy-dune"
    assert said(f"{fill.form_key('open')}-undone") == (False, assign.NOTHING_TO_UNDO)
    # Planned in Roundup's Undo and Your changes' (ui._undo_plan, assign._undo_change): the row as it was drawn.
    c = _assign(db, "open", "bay-cedar")
    drawn = db.get("assignments", c)
    _reuse(db, c, "group", "ash-ridge")
    ui._undo_plan(ctx, drawn, "TB - Open Lesson", "plans-x")
    assign._undo_change(ctx, [drawn], "TB - Open Lesson", "yc-x")
    assert db.get("assignments", c)["event_id"] == "group"
    assert said("plans-x") == said("yc-x") == (False, assign.NOTHING_TO_UNDO)
    # Change this booking's Undo (views/edit.py).
    edit.save(context(db), "group", [{"event_id": "group", "kind": "room", "value": "MPR3", "replaces": ""}],
              "AR - Morning Group", "ed-said", True)
    ids, *_rest = st.session_state[edit.UNDO]["ed-said"]
    _reuse(db, ids[0], "open", "MPR2")
    assert not edit._still_saved(ctx, st.session_state[edit.UNDO]["ed-said"])
    edit.undo(ctx, "ed-said")
    assert db.get("assignments", ids[0])["event_id"] == "open" and said("ed-said") == (False, assign.NOTHING_TO_UNDO)


def test_an_undo_still_takes_back_its_own_row_and_the_other_lines_about_it_go():
    db = fresh()
    ctx = context(db)
    edit.save(ctx, "group", [{"event_id": "group", "kind": "room", "value": "MPR3", "replaces": ""}],
              "AR - Morning Group", "ed-said", True)
    ids = st.session_state[edit.UNDO]["ed-said"][0]
    assert edit._still_saved(context(db), st.session_state[edit.UNDO]["ed-said"])
    ui._undo_plan(context(db), db.get("assignments", ids[0]), "AR - Morning Group", "plans-y")
    assert db.get("assignments", ids[0]) is None
    # Change this booking's line and its Undo went with it: no Undo left on screen for a row that's gone.
    assert "ed-said" not in st.session_state[edit.UNDO] and said("ed-said") is None
    assert said("plans-y")[0] is True


# ---------------------------------------------------------------------------
# An older store file: made again with ids never given again, every row kept, two workers at once
# ---------------------------------------------------------------------------
OLD_ASSIGNMENTS = ("CREATE TABLE assignments (id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, kind TEXT NOT NULL, "
                   "value TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft', created_by_role TEXT, "
                   "created_at TEXT NOT NULL)")


def _older_file(folder) -> None:
    conn = sqlite3.connect(folder / store.DB_FILE)
    conn.execute(OLD_ASSIGNMENTS)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('version', '5')")
    for i, who in enumerate(("ash-ridge", "bay-cedar", "cy-dune"), start=1):
        conn.execute("INSERT INTO assignments (event_id, kind, value, status, created_by_role, created_at) VALUES "
                     "(?, 'staff', ?, 'published', ?, ?)", (f"e{i}", who, PM, f"2026-12-0{i}T09:00:00"))
    conn.execute("DELETE FROM assignments WHERE id = 2")
    conn.commit()
    conn.close()


def test_an_older_store_file_keeps_every_row_and_never_gives_an_id_again(tmp_path):
    _older_file(tmp_path)
    db = Store.open("real", tmp_path)
    rows = db.rows("assignments")
    assert list(rows["id"]) == [1, 3] and list(rows["value"]) == ["ash-ridge", "cy-dune"]
    assert list(rows["created_at"]) == ["2026-12-01T09:00:00", "2026-12-03T09:00:00"]
    assert "replaces" in rows.columns and db.version() == 5  # the new column added; nothing it reads changed
    sql = db.conn.execute("SELECT sql FROM sqlite_master WHERE name = 'assignments'").fetchone()[0]
    assert "AUTOINCREMENT" in sql
    db.remove("assignments", 3, PM, "Undone")
    assert _assign(db, "e9", "bay-cedar") == 4  # never 3 again
    again = Store.open("real", tmp_path)  # another worker, the next start: nothing to do twice
    assert list(again.rows("assignments")["id"]) == [1, 4]


def test_two_workers_opening_an_older_file_at_once_both_open_it(tmp_path, monkeypatch):
    _older_file(tmp_path)
    path = tmp_path / store.DB_FILE
    behind = Store(sqlite3.connect(path, check_same_thread=False), "real", path)
    first = Store.open("real", tmp_path)  # makes the tables again
    looked = behind._reused_id_tables  # the second worker looked just before the first one did it
    stale = [("assignments", OLD_ASSIGNMENTS)]
    calls = iter([stale])
    monkeypatch.setattr(behind, "_reused_id_tables", lambda: next(calls, None) or looked())
    behind._create()  # finds nothing left to do inside its own write, and opens
    assert list(behind.rows("assignments")["id"]) == list(first.rows("assignments")["id"]) == [1, 3]
    # A worker that can't get the file in time leaves it to the next opening, which does it.
    other = tmp_path / "other"
    other.mkdir()
    _older_file(other)
    hold = sqlite3.connect(other / store.DB_FILE, timeout=0)
    hold.execute("BEGIN IMMEDIATE")
    late = Store(sqlite3.connect(other / store.DB_FILE, timeout=0.1, check_same_thread=False), "real",
                 other / store.DB_FILE)
    assert late._never_reuse_ids() == 0 and len(late.rows("assignments")) == 2
    hold.rollback()
    hold.close()
    assert late._never_reuse_ids() == 1 and list(late.rows("assignments")["id"]) == [1, 3]


# ---------------------------------------------------------------------------
# cp2 #33: no "Select all" where it would put everyone on one booking
# ---------------------------------------------------------------------------
def _multiselects(path) -> list[ast.Call]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "multiselect"]


@pytest.mark.parametrize("name", ["edit.py", "my_availability.py", "prepare.py"])
def test_lists_that_pick_people_rooms_or_days_have_no_select_all(name):
    calls = _multiselects(C.ROOT / "roundup" / "views" / name)
    assert calls
    for call in calls:
        given = {k.arg: k.value for k in call.keywords}
        assert "select_all" in given and given["select_all"].value is False, (name, call.lineno)
    # Offer's "Who to ask" keeps it: asking everyone free is what it is for.
    [offer] = _multiselects(C.ROOT / "roundup" / "views" / "offer.py")
    assert "select_all" not in {k.arg for k in offer.keywords}


# ---------------------------------------------------------------------------
# cp2 #20 and #21: one Undo per change, and the pop-up reads the booking again after it
# ---------------------------------------------------------------------------
def test_planned_in_roundup_gives_no_second_undo_for_a_change_this_booking_save(monkeypatch):
    db = fresh()
    ctx = context(db)
    edit.save(ctx, "group", [{"event_id": "group", "kind": "room", "value": "MPR3", "replaces": ""}],
              "AR - Morning Group", "ed-said", True)
    [aid] = st.session_state[edit.UNDO]["ed-said"][0]
    drawn: list[str] = []
    monkeypatch.setattr(ui, "action_button", lambda verb, label, key, *a, **k: drawn.append(key))
    ctx = context(db)
    ui.plan_block(ctx.by_id["group"], ctx, "d")
    assert ui.wkey("plan-undo", "d", aid) not in drawn  # its Undo is beside the line that says it was saved
    st.session_state[edit.UNDO].clear()
    drawn.clear()
    ui.plan_block(ctx.by_id["group"], ctx, "d")
    assert ui.wkey("plan-undo", "d", aid) in drawn


def test_undo_in_change_this_booking_starts_its_controls_again_from_the_booking():
    db = fresh()
    ctx = context(db)
    st.session_state[edit.EDIT] = {"event_id": "group", "page": "home", "field": "when",
                                   "start": "2026-12-17T10:00:00", "end": "2026-12-17T12:00:00"}
    rows = [{"event_id": "group", "kind": planning.MOVE, "value": "2026-12-17T10:00/2026-12-17T12:00",
             "replaces": "2026-12-17T09:00/2026-12-17T11:00"}]
    edit.save(ctx, "group", rows, "AR - Morning Group", "ed-dlg-said", True)
    # The pop-up drew again after the save: its From and To hold the new time.
    st.session_state[edit.wkey("group", "ed-dlg-said", "from")] = datetime(2026, 1, 1, 10).time()
    st.session_state[edit.wkey("group", "ed-dlg-said", "to")] = datetime(2026, 1, 1, 12).time()
    edit.undo(context(db), "ed-dlg-said")
    assert said("ed-dlg-said") == (True, "Undone: AR - Morning Group. It's back as it was.")
    assert not [k for k in st.session_state if str(k).startswith(edit.wkey("group"))]  # nothing reads as pending
    assert "start" not in st.session_state[edit.EDIT] and "end" not in st.session_state[edit.EDIT]
    assert context(db).by_id["group"]["start"] == pd.Timestamp("2026-12-17 09:00")
