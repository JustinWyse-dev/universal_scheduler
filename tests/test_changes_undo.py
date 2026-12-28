"""Your changes are yours, and Undo works on everything (Wave 17, changes-undo): each audit line keeps a one-way tag of
the person who made it (Store.as_person, audit_log.by_key) and which click it came from (Store.batch,
audit_log.batch); Store.undo and Store.undo_batch take back any change the store recorded, by the one who made it;
roundup/changes.py lists a person's changes, everyone's and a booking's history, one line per click; and
views/changes_view.py draws Your changes with Undo where it works.

Invented people and bookings only. Utah's clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import calendars, changes, data, planning, rules, ui
from roundup import config as C
from roundup import store as rstore
from roundup.store import NotAllowed, NothingToUndo, Store
from roundup.views import changes_view

from .conftest import ev, events, person, staff_df

PM, STAFF, LEAD, VT = "Program manager", "Staff member", "Leadership", "Volunteer team"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def crew() -> pd.DataFrame:
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("cal-dune", name="Cal Dune", department="Equestrian"))


def bookings() -> pd.DataFrame:
    return events(
        ev("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
           event_id="group"),
        ev("AR - Second Group", start="2026-12-17 13:00", end="2026-12-17 14:00", staff=["ash-ridge"],
           event_id="second"),
        ev("AR - Third Group", start="2026-12-18 09:00", end="2026-12-18 10:00", staff=["ash-ridge"],
           event_id="third"),
        ev("EQ - Barn Lesson", start="2026-12-17 09:00", end="2026-12-17 10:00", staff=["cal-dune"],
           event_id="barn", department="Equestrian"),
        ev("AR - Early Group", start="2026-12-16 06:00", end="2026-12-16 08:00", staff=["bay-cedar"],
           event_id="early"))


def context(db: Store, role: str = PM, programs=()) -> ui.Context:
    staff = crew()
    plans = planning.Plans.from_store(db)
    merged = calendars.assign(planning.merge(bookings(), plans, staff), staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None),
                           resources=pd.DataFrame(columns=["resource_id", "name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, departments=list(programs)), default_day=NOW.date(), store=db, plans=plans)


def by_id() -> dict:
    return {e["event_id"]: e for e in bookings().to_dict("records")}


def assign_staff(db: Store, event_id: str = "group", who: str = "bay-cedar", role: str = PM) -> int:
    return db.add("assignments", role, f"Draft: {who} on {event_id}", event_id=event_id, kind="staff", value=who,
                  status="draft", created_by_role=role)


def last_line(db: Store) -> dict:
    return db.rows("audit_log").iloc[-1].to_dict()


def staff_on(db: Store, event_id: str) -> list[str]:
    plans = planning.Plans.from_store(db)
    merged = planning.merge(bookings(), plans, crew())
    return list(merged.loc[merged["event_id"] == event_id, "staff"].iloc[0])


def read(db: Store) -> pd.DataFrame:
    return changes.attach(db.rows("audit_log"), {t: db.rows(t) for t in changes_view.READ_TABLES})


# ---------------------------------------------------------------------------
# a, j: who made it, which click, and an older store file
# ---------------------------------------------------------------------------
def test_a_a_persons_face_records_their_key_and_the_plain_store_records_none():
    db = fresh()
    assign_staff(db.as_person("k1"))
    assign_staff(db, "third")
    log = db.rows("audit_log")
    assert list(log["by_key"]) == ["k1", ""]
    assert db.as_person("") is db
    assert type(db.as_person("k1")) is type(db.as_person("k1"))  # one class per key
    assert type(db.as_person("k1").as_person("k2")).BY_KEY == "k2"  # never stacked
    assert db.as_person("k1").__dict__ is db.__dict__  # the same store, not a copy


def test_a_an_admins_face_keeps_both_marks():
    db = fresh()
    face = ui.admin_store(db).as_person("k9")
    assert isinstance(face, ui.AdminStore)
    assign_staff(face)
    row = last_line(db)
    assert row["by_key"] == "k9" and int(row["by_admin"]) == 1


def test_one_click_is_one_batch_and_a_batch_in_a_batch_is_the_outer_one():
    db = fresh()
    assign_staff(db)
    assign_staff(db, "third")
    a, b = db.rows("audit_log")["batch"]
    assert a and b and a != b  # outside a batch each write is its own
    with db.batch() as outer:
        assign_staff(db, "second")
        with db.batch() as inner:
            assign_staff(db, "barn", "cal-dune")
        assert inner == outer
    assert list(db.rows("audit_log")["batch"].iloc[-2:]) == [outer, outer]
    db.change_booking(PM, [{"event_id": "group", "kind": "room", "value": "MPR1"},
                           {"event_id": "group", "kind": "move", "value": "2026-12-17T10:00/2026-12-17T12:00"}],
                      "Changed AR - Morning Group", publish=True)
    assert db.rows("audit_log")["batch"].iloc[-4:].nunique() == 1  # Change this booking: one click


def test_j_an_older_store_file_opens_and_gains_the_two_columns(tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    con = sqlite3.connect(folder / rstore.DB_FILE)
    con.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, role TEXT NOT NULL, "
                "action TEXT NOT NULL, table_name TEXT NOT NULL, record_id INTEGER, summary TEXT, by_admin INTEGER, "
                "created_at TEXT)")
    con.execute("INSERT INTO audit_log (at, role, action, table_name, record_id, summary) VALUES "
                "('2026-12-15T09:00:00', 'Program manager', 'added', 'assignments', 1, 'Draft: old')")
    con.commit()
    con.close()
    db = Store.open("real", folder)
    have = {r[1] for r in db.conn.execute("PRAGMA table_info(audit_log)")}
    assert {"by_key", "batch", "event_id"} <= have
    assert db.rows("audit_log").iloc[0]["summary"] == "Draft: old"
    again = Store.open("real", folder)  # a second worker opening the same file: no error
    assign_staff(again)
    assert last_line(again)["batch"]
    db.conn.close()
    again.conn.close()


# ---------------------------------------------------------------------------
# b, c, d, e, i: Store.undo and undo_batch
# ---------------------------------------------------------------------------
def test_b_another_persons_change_is_refused():
    db = fresh()
    rid = assign_staff(db.as_person("k1"))
    aid = int(last_line(db)["id"])
    with pytest.raises(NotAllowed, match="Only the person who made a change can undo it."):
        db.as_person("k2").undo(PM, aid)
    with pytest.raises(NotAllowed, match="Only the person who made a change can undo it."):
        db.undo(PM, aid, by_key="k2")
    assert db.get("assignments", rid) is not None  # nothing written
    db.undo(PM, aid, by_key="k1")
    assert db.get("assignments", rid) is None
    undone = last_line(db)
    assert undone["action"] == rstore.UNDONE and undone["by_key"] == "k1"


def test_with_nobody_signed_in_another_roles_change_is_refused_and_a_role_without_the_right_too():
    db = fresh()
    assign_staff(db)
    aid = int(last_line(db)["id"])
    with pytest.raises(NotAllowed, match="Only the person"):
        db.undo(LEAD, aid)
    db.confirm_shift(STAFF, "ash-ridge", "ash-ridge", "group", rstore.DECLINED)
    with pytest.raises(NotAllowed):  # a staff member answers again; Undo is a planner's
        db.undo(STAFF, int(last_line(db)["id"]))


def test_undo_of_an_assignment_takes_it_off_and_only_once():
    db = fresh()
    rid = assign_staff(db)
    db.publish(PM, "assignments", [rid], "Published: Bay C. on AR - Morning Group")
    assert "bay-cedar" in staff_on(db, "group")
    said = db.undo_batch(PM, last_line(db)["batch"])  # Assign and publish: one click, off it comes
    assert said.startswith("Undone:")
    assert db.get("assignments", rid) is None and "bay-cedar" not in staff_on(db, "group")
    with pytest.raises(NothingToUndo):
        db.undo_batch(PM, db.rows("audit_log").iloc[-2]["batch"])


def test_undo_of_a_draft_published_later_makes_it_a_draft_again(monkeypatch):
    db = fresh()
    rid = assign_staff(db)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(hours=2))
    db.publish(PM, "assignments", [rid], "Published: Bay C. on AR - Morning Group")
    db.undo(PM, int(last_line(db)["id"]))
    assert db.get("assignments", rid)["status"] == rstore.DRAFT


def test_undo_of_a_move_puts_the_booking_back():
    db = fresh()
    db.change_booking(PM, [{"event_id": "group", "kind": "move", "value": "2026-12-17T10:00/2026-12-17T12:00",
                            "replaces": "2026-12-17T09:00/2026-12-17T11:00"}], "Moved AR - Morning Group",
                      publish=True)
    moved = planning.merge(bookings(), planning.Plans.from_store(db), crew())
    assert pd.Timestamp(moved.loc[moved["event_id"] == "group", "start"].iloc[0]).hour == 10
    db.undo_batch(PM, last_line(db)["batch"], now=NOW, events_by_id=by_id())
    back = planning.merge(bookings(), planning.Plans.from_store(db), crew())
    assert pd.Timestamp(back.loc[back["event_id"] == "group", "start"].iloc[0]).hour == 9
    assert db.rows("assignments").empty


def test_c_undo_of_a_cant_make_it_said_for_someone_puts_them_back_on():
    db = fresh()
    db.confirm_shift(STAFF, "ash-ridge", "ash-ridge", "group", rstore.CONFIRMED)
    db.confirm_shift(PM, "", "ash-ridge", "group", rstore.DECLINED, summary="Ash R. can't make it: AR - Morning Group")
    assert "ash-ridge" not in staff_on(db, "group")
    db.undo(PM, int(last_line(db)["id"]), now=NOW, events_by_id=by_id())
    assert "ash-ridge" in staff_on(db, "group")
    answers = db.rows("confirmations")
    assert list(answers["state"]) == [rstore.CONFIRMED] and list(answers["status"]) == ["active"]  # theirs stands


def test_d_undo_of_time_off_a_planner_added_removes_those_days():
    db = fresh()
    with db.batch() as click:
        for d in (date(2026, 12, 17), date(2026, 12, 18)):
            db.propose_availability(PM, "", "ash-ridge", f"Added Ash Ridge: time off, {d:%a %b} {d.day}, all day",
                                    "availability_exceptions", day=d.isoformat(), kind="off", start_time=None,
                                    end_time=None)
    assert len(db.rows("availability_exceptions")) == 2
    said = db.undo_batch(PM, click, now=NOW)
    assert db.rows("availability_exceptions").empty
    assert said == "Undone: 2 changes"
    db.propose_availability(PM, "", "ash-ridge", "Added: time off", "availability_exceptions",
                            day="2026-12-19", kind="off", start_time=None, end_time=None)
    db.undo(PM, int(last_line(db)["id"]), now=NOW)
    assert db.rows("availability_exceptions").empty


def test_e_undo_batch_reverses_a_mark_out_of_three_shifts_and_its_time_off_in_one_go():
    db = fresh()
    with db.batch() as click:
        db.decline_shifts(PM, "", "ash-ridge", ["group", "second", "third"])
        for d in (date(2026, 12, 17), date(2026, 12, 18)):
            db.propose_availability(PM, "", "ash-ridge", "Added Ash Ridge: time off", "availability_exceptions",
                                    day=d.isoformat(), kind="off", start_time=None, end_time=None)
    assert all("ash-ridge" not in staff_on(db, e) for e in ("group", "second", "third"))
    db.undo_batch(PM, click, now=NOW, events_by_id=by_id())
    assert all("ash-ridge" in staff_on(db, e) for e in ("group", "second", "third"))
    assert db.rows("availability_exceptions").empty and db.rows("confirmations").empty
    undone = db.rows("audit_log").iloc[-5:]
    assert set(undone["action"]) == {rstore.UNDONE} and undone["batch"].nunique() == 1
    assert undone["batch"].iloc[0] != click  # an Undo is its own change


def test_e_undo_batch_is_all_or_nothing():
    db = fresh()
    with db.batch() as click:
        db.decline_shifts(PM, "", "ash-ridge", ["group", "early"])  # "early" started at 6:00 AM today
    with pytest.raises(NotAllowed, match=rstore.STARTED):
        db.undo_batch(PM, click, now=NOW, events_by_id=by_id())
    assert len(db.rows("confirmations")) == 2  # nothing written


def test_i_a_change_to_a_booking_that_has_started_cant_be_undone_store_and_may_undo_agree():
    db = fresh()
    assign_staff(db, "early", "ash-ridge")
    aid = int(last_line(db)["id"])
    rows = read(db)
    line = rows[rows["id"] == aid].iloc[0].to_dict()
    assert not changes.may_undo(line, PM, "", NOW, by_id())
    with pytest.raises(NotAllowed, match="It has started, so it can't be undone here."):
        db.undo(PM, aid, now=NOW, events_by_id=by_id())
    assign_staff(db, "group")
    aid2 = int(last_line(db)["id"])
    rows = read(db)
    assert changes.may_undo(rows[rows["id"] == aid2].iloc[0].to_dict(), PM, "", NOW, by_id())
    db.undo(PM, aid2, now=NOW, events_by_id=by_id())


def test_an_offer_and_a_hand_up_and_an_ask_come_back():
    db = fresh()
    batch = db.offer_shift(PM, "group", "instructor", ["bay-cedar", "cal-dune"])
    db.undo(PM, int(last_line(db)["id"]), now=NOW, events_by_id=by_id())
    assert set(db.rows("shift_offers", batch=batch)["status"]) == {rstore.OFFER_WITHDRAWN}
    hid = db.offer_help(STAFF, "bay-cedar", "group", "instructor")
    with pytest.raises(NotAllowed):  # someone else's hand
        db.undo(STAFF, int(last_line(db)["id"]), own_staff_id="cal-dune")
    db.undo(STAFF, int(last_line(db)["id"]), own_staff_id="bay-cedar")
    assert db.get("help_offers", hid)["status"] == rstore.HELP_WITHDRAWN
    ask = db.ask_to_offer(PM, "group", "volunteers")
    db.undo(PM, int(last_line(db)["id"]))
    assert db.get("offer_asks", ask)["state"] == rstore.ASK_WITHDRAWN


def test_a_check_in_or_a_review_is_never_undone_here():
    db = fresh()
    db.add("reviews", PM, "In hand", violation_key="k", rule_id="r", state="in_hand", reviewed_by_role=PM)
    with pytest.raises(NotAllowed, match=rstore.NOT_UNDOABLE):
        db.undo(PM, int(last_line(db)["id"]))


# ---------------------------------------------------------------------------
# f, g, h: changes.mine, history, lines
# ---------------------------------------------------------------------------
def test_f_mine_with_a_key_lists_only_that_keys_rows():
    db = fresh()
    assign_staff(db.as_person("k1"))
    assign_staff(db.as_person("k2"), "third")
    assign_staff(db.as_person("k1"), "barn", "cal-dune")
    rows = changes.mine(read(db), role=PM, by_key="k1", now=NOW)
    assert list(rows["event_id"]) == ["barn", "group"]  # newest first
    assert list(changes.mine(read(db), role=PM, by_key="k2", now=NOW)["event_id"]) == ["third"]


def test_f_mine_with_no_key_lists_this_roles_rows_in_my_programs():
    db = fresh()
    assign_staff(db)  # Recreation
    assign_staff(db, "barn", "cal-dune")  # Equestrian
    assign_staff(db, "third", role=LEAD)
    db.propose_availability(PM, "", "ash-ridge", "Added: time off", "availability_exceptions", day="2026-12-19",
                            kind="off", start_time=None, end_time=None)
    rows = changes.mine(read(db), role=PM, programs=["Recreation"], events_by_id=by_id(), now=NOW)
    assert set(rows["table_name"]) == {"assignments", "availability_exceptions"}
    assert list(rows.loc[rows["table_name"] == "assignments", "event_id"]) == ["group"]
    assert len(changes.mine(read(db), role=PM, events_by_id=by_id(), now=NOW)) == 3  # none picked: every program
    assert list(changes.mine(read(db), role=LEAD, programs=["Equestrian"], events_by_id=by_id(),
                             now=NOW)["event_id"]) == ["third"]


def test_f_a_duty_this_role_added_with_no_program_stays_in_its_changes():
    """A duty added with no program is a booking of no department once the schedule has it: it is still this role's
    change, under My programs too (it vanished from Your changes once the duty was on the schedule)."""
    db = fresh()
    rid = db.add("duties", PM, "Added Opening shift", title="Opening", kind="opening", day="2026-12-17",
                 start_time="07:30", end_time="08:00")
    schedule = {**by_id(), f"duty-{rid}": {"event_id": f"duty-{rid}", "department": "", "start": "2026-12-17 07:30"}}
    rows = changes.mine(read(db), role=PM, programs=["Recreation"], events_by_id=schedule, now=NOW)
    assert list(rows["event_id"]) == [f"duty-{rid}"]


def test_check_ins_are_in_no_list():
    db = fresh()
    db.add("check_ins", LEAD, "Checked in an instructor", check=False, day="2026-12-16", program="Ski & Snowboard",
           kind="instructor", slot="ash-ridge", state="in", at=NOW.isoformat(), by_role=LEAD)
    log = read(db)
    assert changes.mine(log, role=LEAD, now=NOW).empty and changes.everyone(log, now=NOW).empty


def test_g_history_lists_a_bookings_changes_newest_first(monkeypatch):
    db = fresh()
    rid = assign_staff(db)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(minutes=5))
    db.publish(PM, "assignments", [rid], "Published: Bay C. on AR - Morning Group")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(minutes=9))
    db.confirm_shift(PM, "", "ash-ridge", "group", rstore.DECLINED, summary="Ash R. can't make it")
    assign_staff(db, "third")
    later = NOW + timedelta(minutes=10)
    found = changes.history(read(db), "group", role=PM, now=later, events_by_id=by_id())
    assert [h["summary"] for h in found] == ["Ash R. can't make it", "Published: Bay C. on Archery · Morning Group"]
    assert found[0]["words"] == "7:09 AM · Program manager · Ash R. can't make it"
    assert all(h["may_undo"] for h in found)
    assert not any(h["may_undo"] for h in changes.history(read(db), "group", role=LEAD, now=later,
                                                          events_by_id=by_id()))


def test_g_history_keeps_a_change_after_it_is_undone_or_its_row_is_gone():
    """Each audit line names its booking as it was written (audit_log.event_id), so a booking's history still shows a
    "can't make it" and its Undo, and a draft discarded, after their rows have left the store."""
    db = fresh()
    db.confirm_shift(PM, "", "ash-ridge", "group", rstore.DECLINED, summary="Ash R. can't make it: AR - Morning Group")
    db.undo(PM, int(last_line(db)["id"]), now=NOW, events_by_id=by_id())
    rid = assign_staff(db, "group")
    db.remove("assignments", rid, PM, "Discarded the draft: Bay C. on AR - Morning Group")
    assert list(db.rows("audit_log")["event_id"]) == ["group"] * 4
    found = changes.history(read(db), "group", role=PM, now=NOW + timedelta(minutes=1), events_by_id=by_id())
    assert [h["summary"] for h in found][-1] == "Ash R. can't make it: Archery · Morning Group"
    assert any(h["summary"].startswith("Undone:") for h in found)
    assert not any(h["may_undo"] for h in found)  # nothing left to take back
    db.propose_availability(PM, "", "ash-ridge", "Added: time off", "availability_exceptions", day="2026-12-19",
                            kind="off", start_time=None, end_time=None)
    assert last_line(db)["event_id"] == ""  # time off is about no booking


def test_h_two_audit_rows_of_one_publish_make_one_line_and_a_draft_and_its_publish_show_once():
    db = fresh()
    a, b = assign_staff(db), assign_staff(db, "third")
    db.publish(PM, "assignments", [a, b], "Published 2 drafts")
    found = changes.lines(changes.mine(read(db), role=PM, now=NOW))
    assert [x["summary"] for x in found] == ["Published 2 drafts"]
    assert found[0]["count"] == 2 and found[0]["undo"][0] == "batch"


def test_h_assign_and_publish_shows_once_as_published():
    db = fresh()
    rid = assign_staff(db)
    db.publish(PM, "assignments", [rid], "Published: Bay C. on AR - Morning Group")
    found = changes.lines(changes.mine(read(db), role=PM, now=NOW))
    assert [x["summary"] for x in found] == ["Published: Bay C. on AR - Morning Group"]


def test_h_older_lines_with_no_batch_fold_by_role_minute_and_words():
    at = "2026-12-16T06:30:00"
    log = pd.DataFrame([
        {"id": 1, "at": at, "role": PM, "action": "published", "table_name": "assignments", "record_id": 1,
         "summary": "Published: Ash R. on A", "batch": None, "event_id": "group"},
        {"id": 2, "at": at, "role": PM, "action": "published", "table_name": "assignments", "record_id": 2,
         "summary": "Published: Bay C. on B", "batch": None, "event_id": "third"},
        {"id": 3, "at": at, "role": PM, "action": "added", "table_name": "confirmations", "record_id": 1,
         "summary": "Confirmed: C", "batch": None, "event_id": "group"}])
    found = changes.lines(log)
    assert [x["summary"] for x in found] == ["Confirmed: C", "Published 2 assignments"]
    assert found[1]["undo"] is None  # no one click to take back


def test_h_older_lines_that_name_no_row_are_counted_one_each_in_words():
    """Two change requests asked for in one minute (lines with no record id, as the sample's seed holds) are two
    changes, said in words: never "Added 1 change requests"."""
    at = "2026-12-16T06:30:00"
    log = pd.DataFrame([
        {"id": i, "at": at, "role": PM, "action": "added", "table_name": "change_requests", "record_id": None,
         "summary": f"Asked for a staff swap on {name}", "batch": None, "event_id": ""}
        for i, name in ((1, "A"), (2, "B"))])
    found = changes.lines(log)
    assert [(x["summary"], x["count"]) for x in found] == [("Added 2 change requests", 2)]


def test_a_mark_out_reads_by_its_first_answer_never_added_2_shift_answers():
    """Someone called out writes one answer per shift in one click: the line says whose and which, by the first
    and how many more (changes.SAID_EACH), as each answer's own words do."""
    db = fresh()
    face = db.as_person("k1")
    with face.batch():
        face.decline_shifts(PM, "", "ash-ridge", ["group", "second"],
                            summaries={"group": "Ash R. can't make it: Archery · Group", "second": "Ash R. can't make it: B"})
    found = changes.lines(changes.mine(read(db), role=PM, by_key="k1", now=NOW))
    assert [x["summary"] for x in found] == ["Ash R. can't make it: Archery · Group (and 1 more)"]
    assert "shift answers" not in found[0]["summary"]


def test_every_table_has_words():
    assert {t for t in rstore.TABLES if t not in ("audit_log", *rstore.QUIET_TABLES)} <= set(changes.TABLE_WORDS)


def test_everyone_never_carries_the_key():
    db = fresh()
    assign_staff(db.as_person("k1"))
    rows = changes.everyone(read(db), now=NOW)
    assert "by_key" not in rows.columns and list(rows["role"]) == [PM]


# ---------------------------------------------------------------------------
# The view: Your changes with Undo on every line that can be undone
# ---------------------------------------------------------------------------
def test_the_view_lists_yours_with_undo_and_says_what_undo_did(monkeypatch):
    db = fresh()
    face = db.as_person("k1")
    with face.batch():
        face.decline_shifts(PM, "", "ash-ridge", ["group", "second"])
        face.propose_availability(PM, "", "ash-ridge", "Added Ash Ridge: time off", "availability_exceptions",
                                  day="2026-12-17", kind="off", start_time=None, end_time=None)
    assign_staff(db.as_person("k2"), "third")
    ctx = context(face)
    found = changes_view.lines_for(ctx, now=NOW)
    assert len(found) == 1 and changes_view.can_undo(ctx, found[0], NOW)
    assert found[0]["summary"] == "Can't make it: group (and 2 more)"  # the first line written leads
    assert changes_view.undo_words(ctx, found[0]) == (
        "Undone: Ash R. is back on 2 shifts, and time off on Thu Dec 17 is gone.")
    said = {}
    monkeypatch.setattr(changes_view.assign, "note", lambda msg, where="", ok=True, shows=None: said.update(
        {where: (ok, msg)}))
    monkeypatch.setattr(changes_view.assign, "forget_undone", lambda ids: None)
    changes_view.do_undo(ctx, found[0], "here")
    assert said["here"] == (True, "Undone: Ash R. is back on 2 shifts, and time off on Thu Dec 17 is gone.")
    assert db.rows("confirmations").empty and db.rows("availability_exceptions").empty
    after = changes_view.lines_for(context(face), now=NOW)
    # The Undo is one line in its own words: what it took back on each row, as one sentence (each booking's History
    # keeps only its own row's words, cp3a), never "(and 2 more)" or "Undone: 3 changes".
    assert after[0]["summary"].startswith("Undone: Ash R. is back on ")
    assert after[0]["summary"].endswith(", and time off on Thu Dec 17 is gone.")
    assert "(and" not in after[0]["summary"] and "changes" not in after[0]["summary"]
    assert not any(changes_view.can_undo(ctx, x, NOW) for x in after)  # its line and the Undo's own: no Undo


def test_the_view_for_another_person_shows_none_of_their_changes():
    db = fresh()
    assign_staff(db.as_person("k1"))
    assert changes_view.lines_for(context(db.as_person("k2")), now=NOW) == []


def test_leadership_sees_everyones_changes_with_no_undo():
    db = fresh()
    assign_staff(db)
    ctx = context(db, LEAD)
    assert changes_view.lines_for(ctx, now=NOW) == []
    every = changes_view.lines_for(ctx, now=NOW, whose=changes_view.WHOSE[1])
    assert len(every) == 1 and every[0]["role"] == PM
    assert ">Program manager<" in changes_view.line_html(ctx, every[0], NOW, role=True)  # whose role, never a name
    assert not changes_view.can_undo(ctx, every[0], NOW)


def test_the_view_draws_in_a_running_app():
    from streamlit.testing.v1 import AppTest

    def page():
        from datetime import datetime as dt
        from types import SimpleNamespace as NS

        import pandas as pd_
        from roundup import data as data_
        from roundup import rules as rules_
        from roundup import ui as ui_
        from roundup.store import Store as Store_
        from roundup.views import changes_view as cv
        from roundup import config as C_
        data_.mountain_now = lambda: dt(2026, 12, 16, 7, 0)
        db_ = Store_.open("sample", seed=C_.ROOT / "does-not-exist.json")
        db_.add("assignments", "Program manager", "Draft: Bay C. on the group", event_id="x", kind="staff",
                value="bay-cedar", status="draft", created_by_role="Program manager")
        snap = NS(events=pd_.DataFrame(columns=["event_id", "title", "start", "department"]),
                  staff=pd_.DataFrame(columns=["staff_id", "name", "role", "department"]), mode="sample",
                  window=(None, None), resources=pd_.DataFrame(columns=["resource_id", "name"]))
        ctx_ = ui_.Context(snap=snap, violations=pd_.DataFrame(columns=rules_.VIOLATION_COLUMNS),
                           attention=pd_.DataFrame(), view=ui_.View(role="Program manager"),
                           default_day=dt(2026, 12, 16).date(), store=db_, plans=None)
        cv.render(ctx_, key="t")

    at = AppTest.from_function(page, default_timeout=60).run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown).replace("\xa0", " ")
    assert "Draft: Bay C. on the group" in text
    assert any(b.label == "Undo" for b in at.button)


def test_two_signed_in_program_managers_each_see_only_their_own_and_cant_undo_the_others():
    """With sign-in on (the fake headers App Service would send), each program manager's store face carries their
    one-way tag (the lead wires ui.Context to it, L2): each sees only their own changes, and neither undoes the
    other's."""
    import base64
    import json

    from roundup import auth

    def headers(email: str) -> dict[str, str]:
        claims = [{"typ": "name", "val": email.split("@")[0].title()}, {"typ": "roles", "val": "Roundup.ProgramManager"}]
        body = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": "roles"}
        return {auth.PRINCIPAL_HEADER: base64.b64encode(json.dumps(body).encode()).decode("ascii"),
                auth.PRINCIPAL_NAME_HEADER: email}
    env = {"ROUNDUP_AUTH": "azure"}
    one = auth.current_user(headers("pm.one@example.org"), env)
    two = auth.current_user(headers("pm.two@example.org"), env)
    assert auth.roundup_role(one) == auth.roundup_role(two) == PM
    db = fresh()
    first, second = db.as_person(auth.signin_key(one)), db.as_person(auth.signin_key(two))
    assert type(first).BY_KEY != type(second).BY_KEY and "example" not in type(first).BY_KEY
    assign_staff(first)
    assign_staff(second, "third")
    mine1, mine2 = changes_view.lines_for(context(first), now=NOW), changes_view.lines_for(context(second), now=NOW)
    assert [x["event_id"] for x in mine1] == ["group"] and [x["event_id"] for x in mine2] == ["third"]
    with pytest.raises(NotAllowed, match=rstore.ONLY_THEIRS):
        second.undo(PM, mine1[0]["id"])
    assert not changes_view.can_undo(context(second), mine1[0], NOW)
    first.undo(PM, mine1[0]["id"], now=NOW, events_by_id=by_id())


def test_a_person_put_on_a_booking_whose_offers_then_closed_as_filled_has_no_undo():
    db = fresh()
    db.offer_shift(PM, "group", "instructor", ["cal-dune"])
    assign_staff(db)
    aid = int(last_line(db)["id"])
    db.close_filled_offers(PM, "group", "instructor")
    rows = read(db)
    assert not changes.may_undo(rows[rows["id"] == aid].iloc[0].to_dict(), PM, "", NOW, by_id())
    with pytest.raises(NotAllowed, match=rstore.OFFERS_CLOSED):
        db.undo(PM, aid, now=NOW, events_by_id=by_id())


def _signin_headers(email: str, role: str = "Roundup.ProgramManager") -> dict[str, str]:
    """The headers App Service would send for an invented signed-in person."""
    import base64
    import json

    from roundup import auth
    claims = [{"typ": "name", "val": email.split("@")[0].title()}, {"typ": "roles", "val": role}]
    body = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": "roles"}
    return {auth.PRINCIPAL_HEADER: base64.b64encode(json.dumps(body).encode()).decode("ascii"),
            auth.PRINCIPAL_NAME_HEADER: email}


def test_the_page_store_is_the_signed_in_persons_face_and_the_plain_store_with_sign_in_off(monkeypatch):
    """ui.signed_in_store (what ui.context writes through): with sign-in off it is the store itself; with sign-in on
    each person's face carries their one-way tag, never their address, and an admin's face keeps its mark too."""
    from roundup import auth
    db = fresh()
    monkeypatch.delenv(auth.AUTH_ENV, raising=False)
    assert ui.signed_in_store(db) is db and ui.signed_in_store(None) is None
    monkeypatch.setenv(auth.AUTH_ENV, "azure")
    for email in ("pm.one@example.org", "pm.two@example.org"):
        monkeypatch.setattr(auth, "request_headers", lambda e=email: _signin_headers(e))
        face = ui.signed_in_store(db)
        assert type(face).BY_KEY == auth.signin_key(auth.current_user()) and "example" not in type(face).BY_KEY
        assign_staff(face, "group" if email.startswith("pm.one") else "third")
    keys = read(db)["by_key"].tolist()
    assert len(set(keys)) == 2 and "" not in keys
    admin = ui.signed_in_store(ui.admin_store(db))
    assert type(admin).BY_ADMIN and type(admin).BY_KEY == auth.signin_key(auth.current_user())


def test_two_program_managers_signed_in_to_the_running_app_write_with_different_tags(monkeypatch):
    """L2 in a running app (ROUNDUP_AUTH=azure, fake headers): ui.context hands each page its person's face, so two
    program managers' changes carry two tags; with sign-in off the page writes with none."""
    from streamlit.testing.v1 import AppTest

    from roundup import auth

    from .test_pages import RUNNER, errors
    faces = []
    real = Store.as_person

    def spy(self, key):
        faces.append(str(key or ""))
        return real(self, key)
    monkeypatch.setattr(Store, "as_person", spy)
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "find")

    def run(email: str | None) -> None:
        if email is None:
            monkeypatch.delenv(auth.AUTH_ENV, raising=False)
        else:
            monkeypatch.setenv(auth.AUTH_ENV, "azure")
            monkeypatch.setattr(auth, "request_headers", lambda: _signin_headers(email))
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.run()
        assert errors(at) == []
    run("pm.one@example.org")
    one = faces[-1]
    run("pm.two@example.org")
    two = faces[-1]
    assert one and two and one != two and "example" not in one + two
    before = len(faces)
    run(None)
    assert all(face == "" for face in faces[before:])  # nobody signed in: the plain store, no face with a tag


# ---------------------------------------------------------------------------
# cp3a: one click is one unit, in every program it touched; words, not codes
# ---------------------------------------------------------------------------
def _assign_all_across_two_programs(db: Store) -> str:
    """A Recreation manager's "Assign all 2 best fits": one on their own program's booking, one on Equestrian's, in
    one click, each saved and published as the Assign form saves it."""
    with db.batch() as click:
        for eid, who, title in (("group", "bay-cedar", "AR - Morning Group"), ("barn", "ash-ridge", "EQ - Barn Lesson")):
            rid = db.add("assignments", PM, f"Draft: {who} on {title}", event_id=eid, kind="staff", value=who,
                         status="draft", created_by_role=PM)
            db.publish(PM, "assignments", [rid], f"Published: {who} on {title}")
    return click


def test_cp3a_a_click_across_two_programs_is_one_line_that_counts_and_names_both():
    db = fresh()
    _assign_all_across_two_programs(db)
    found = changes.lines(changes.mine(read(db), role=PM, programs=["Recreation"], events_by_id=by_id(), now=NOW))
    assert len(found) == 1 and found[0]["count"] == 2
    said = found[0]["summary"]
    assert said.startswith("Published 2 assignments: ") and "AR - Morning Group" in said and "EQ - Barn Lesson" in said
    assert set(found[0]["event_ids"]) == {"group", "barn"}


def test_cp3a_undo_of_that_line_names_both_and_each_booking_keeps_its_own_words():
    db = fresh()
    _assign_all_across_two_programs(db)
    ctx = context(db, PM, ["Recreation"])
    [line] = changes_view.lines_for(ctx, now=NOW)
    words = changes_view.undo_words(ctx, line)
    assert "Bay C" in words and "Ash R" in words  # both people it takes off, never only the first
    each = changes_view.each_words(ctx, line)
    assert len(each) == 2 and len(set(each.values())) == 2
    said = db.undo_batch(PM, line["batch"], now=NOW, events_by_id=by_id(), words=words, each=each)
    assert said == words
    assert "bay-cedar" not in staff_on(db, "group") and "ash-ridge" not in staff_on(db, "barn")
    undone = db.rows("audit_log").tail(2)
    for _, row in undone.iterrows():  # each booking's History says only what changed on it
        other = "Ash R" if row["event_id"] == "group" else "Bay C"
        assert other not in str(row["summary"]), row["summary"]


def test_cp3a_your_changes_and_changed_since_name_bookings_in_words():
    db = fresh()
    rid = assign_staff(db)
    db.publish(PM, "assignments", [rid], "Published: Bay C. on AR - Morning Group")
    ctx = context(db, PM)
    [line] = changes_view.lines_for(ctx, now=NOW)
    shown = changes_view.line_html(ctx, line, NOW)
    assert "AR - Morning Group" not in shown and "Archery" in shown
    from roundup.views import changed
    body = changed.body_html(ctx, NOW.date(), since=datetime(2026, 12, 16, 0, 0), first=True, now=NOW)
    assert "AR - Morning Group" not in body and "Archery" in body


def test_cp3a_a_line_about_no_booking_that_names_only_another_program_is_not_yours():
    db = fresh()
    db.add("availability_requests", PM, "Asked Ski & Snowboard instructors for their January availability",
           title="January", audience="instructors", department="Ski & Snowboard", first_day="2027-01-01",
           last_day="2027-01-31", due_day="2026-12-20", created_by_role=PM)
    db.propose_availability(PM, "", "ash-ridge", "Added Ash Ridge: time off", "availability_exceptions",
                            day="2026-12-19", kind="off", start_time=None, end_time=None)
    mine = changes.mine(read(db), role=PM, programs=["Recreation"], events_by_id=by_id(), now=NOW)
    said = list(mine["summary"])
    assert "Added Ash Ridge: time off" in said  # about no program: still this role's
    assert not any("Ski & Snowboard" in s for s in said)
    everyone = changes.mine(read(db), role=PM, programs=["Ski & Snowboard"], events_by_id=by_id(), now=NOW)
    assert any("Ski & Snowboard" in s for s in everyone["summary"])
