"""Front-desk check-in in Roundup's own store (store table check_ins, right check_in, Store.check_in, check_ins_on,
prune_check_ins): who may write, a double tap writes once, the audit line names nobody, a check-in moves neither the
schedule's fingerprint, version(), the TV board's "Last change in Roundup" nor Your changes, and rows go after
checkin.KEEP_DAYS. Invented people only; the store is opened in a temporary folder, never data/raw/, and Utah's clock
is pinned."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from roundup import checkin, data, store
from roundup import config as C
from roundup.store import NotAllowed, Store
from roundup.views import assign, changes_view

from .test_your_changes import context

PM, STAFF, LEAD = "Program manager", "Staff member", "Leadership"
SKI = checkin.PROGRAM_SKI
NOW = datetime(2026, 12, 16, 9, 2)  # a Wednesday morning, inside the sample's dates
DAY = NOW.date()
LESSON = "ci:" + "0123456789abcdef"


@pytest.fixture
def clock(monkeypatch):
    """Utah's clock, pinned; tests move it with clock.now = ..."""
    class Clock:
        now = NOW
    monkeypatch.setattr(data, "mountain_now", lambda: Clock.now)
    return Clock


@pytest.fixture
def db(tmp_path, clock) -> Store:
    return Store.open("real", tmp_path)


def tap(db: Store, role: str = LEAD, to: str = checkin.IN, kind: str = checkin.INSTRUCTOR, slot: str = "ash-ridge",
        lesson_key: str = "", **kw) -> str:
    return db.check_in(role, day=kw.pop("day", DAY), program=kw.pop("program", SKI), kind=kind,
                       lesson_key=lesson_key, slot=slot, state=to, **kw)


def log(db: Store):
    return db.rows("audit_log")


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------
def test_the_table_is_there_and_an_older_store_file_gets_it(tmp_path, clock):
    db = Store.open("real", tmp_path)
    assert set(store.columns("check_ins")) == {"id", "day", "program", "lesson_key", "kind", "slot", "state", "at",
                                              "by_role", "by_admin", "created_at"}
    assert store.TABLES["check_ins"][0] == "Roundup_Check_In__c"
    db.conn.execute("DROP TABLE check_ins")  # as a store file from before Wave 14 has it
    db.conn.commit()
    db.conn.close()
    conn = sqlite3.connect(tmp_path / store.DB_FILE)
    assert not conn.execute("SELECT name FROM sqlite_master WHERE name = 'check_ins'").fetchall()
    conn.close()
    again = Store.open("real", tmp_path)
    assert again.rows("check_ins").empty
    assert tap(again) == store.CHECK_IN_DONE and len(again.rows("check_ins")) == 1


# ---------------------------------------------------------------------------
# Who may write
# ---------------------------------------------------------------------------
def test_ski_staff_a_ski_program_manager_and_leadership_check_in(db):
    assert tap(db, STAFF, own_department=SKI) == store.CHECK_IN_DONE
    assert tap(db, PM, mine=(), slot="bay-cedar") == store.CHECK_IN_DONE
    assert tap(db, PM, mine=(SKI, "Recreation"), slot="cole-drift") == store.CHECK_IN_DONE
    assert tap(db, LEAD, slot="dee-fern") == store.CHECK_IN_DONE
    assert len(db.rows("check_ins")) == 4


@pytest.mark.parametrize("role, kw", [
    (STAFF, {"own_department": "Recreation"}), (STAFF, {}), (PM, {"mine": ("Recreation",)}),
    ("Volunteer", {"own_department": SKI}), ("Volunteer team", {}), ("Lodge & operations", {}),
    ("Group reservations", {}), (C.DISPLAY_ROLE, {})])
def test_everyone_else_is_refused(db, role, kw):
    with pytest.raises(NotAllowed, match="Only Ski & Snowboard staff"):
        tap(db, role, **kw)
    assert db.rows("check_ins").empty and log(db).empty


@pytest.mark.parametrize("kw", [{"kind": "volunteer"}, {"to": "maybe"}, {"program": "Equestrian"},
                                {"day": "not a day"}, {"day": 20261216}, {"slot": ""}, {"slot": "  "}])
def test_a_bad_check_in_is_refused(db, kw):
    with pytest.raises(ValueError):
        tap(db, **kw)
    assert db.rows("check_ins").empty and log(db).empty


def test_a_day_may_be_iso_text(db):
    assert tap(db, day="2026-12-16") == store.CHECK_IN_DONE
    assert list(db.rows("check_ins")["day"]) == ["2026-12-16"]


# ---------------------------------------------------------------------------
# What is written
# ---------------------------------------------------------------------------
def test_a_double_tap_writes_once(db, clock):
    assert tap(db) == store.CHECK_IN_DONE
    clock.now = NOW + timedelta(minutes=3)  # another desk, a moment later
    assert tap(db, PM) == store.CHECK_IN_SAME
    rows = db.rows("check_ins")
    assert len(rows) == 1 and len(log(db)) == 1
    assert checkin.read(db, DAY) == {(checkin.INSTRUCTOR, "", "ash-ridge"): pd.Timestamp(NOW)}  # the first time stands


def test_out_with_nothing_in_writes_nothing(db):
    assert tap(db, to=checkin.OUT) == store.CHECK_IN_SAME
    assert db.rows("check_ins").empty and log(db).empty


def test_in_then_out_names_nobody(db):
    assert tap(db) == store.CHECK_IN_DONE
    assert tap(db, kind=checkin.PARTICIPANT, lesson_key=LESSON, slot="1") == store.CHECK_IN_DONE
    assert tap(db, to=checkin.OUT) == store.CHECK_IN_DONE
    assert tap(db, kind=checkin.PARTICIPANT, lesson_key=LESSON, slot="1", to=checkin.OUT) == store.CHECK_IN_DONE
    rows = db.rows("check_ins")
    assert list(rows["state"]) == ["in", "in", "out", "out"] and len(log(db)) == 4
    assert set(rows["by_role"]) == {LEAD} and set(rows["by_admin"]) == {0}
    words = list(log(db)["summary"])
    assert words == ["Checked in an instructor, Wed Dec 16", "Checked in participant 1 of a lesson, Wed Dec 16",
                     "Took back an instructor's check-in, Wed Dec 16",
                     "Took back participant 1's check-in on a lesson, Wed Dec 16"]
    assert not any("ash-ridge" in w or "A.B." in w or "Ash" in w for w in words)
    assert set(log(db)["table_name"]) == {"check_ins"}
    assert checkin.read(db, DAY) == {}


def test_an_admin_check_in_is_marked(tmp_path, clock):
    class Admin(Store):
        BY_ADMIN = True

    db = Admin.open("real", tmp_path)
    tap(db)
    assert list(db.rows("check_ins")["by_admin"]) == [1]
    assert list(log(db)["by_admin"]) == [1]


def test_check_ins_on_reads_one_day_and_program(db):
    tap(db)
    tap(db, day=DAY + timedelta(days=1), slot="bay-cedar")
    rows = db.check_ins_on(DAY, SKI)
    assert list(rows["slot"]) == ["ash-ridge"]
    assert db.check_ins_on(DAY, "Equestrian").empty
    assert list(db.check_ins_on("2026-12-17", SKI)["slot"]) == ["bay-cedar"]
    assert set(store.columns("check_ins")) <= set(db.check_ins_on(DAY, "Equestrian").columns)


def test_write_and_read_go_through_the_store(db):
    assert checkin.write(db, STAFF, day=DAY, kind=checkin.PARTICIPANT, lesson_key=LESSON, slot="2", to=checkin.IN,
                         own_department=SKI) == store.CHECK_IN_DONE
    assert checkin.read(db, DAY) == {(checkin.PARTICIPANT, LESSON, "2"): pd.Timestamp(NOW)}


# ---------------------------------------------------------------------------
# A check-in is no change to the schedule
# ---------------------------------------------------------------------------
def test_a_check_in_moves_no_fingerprint_version_or_last_change(db, clock):
    db.add("assignments", PM, "Draft: Ash on a lesson", event_id="e1", kind="staff", value="ash-ridge",
           status="draft", created_by_role=PM)
    fp, v, last = db.fingerprint(), db.version(), db.last_change()
    assert last
    clock.now = NOW + timedelta(minutes=5)
    tap(db)
    assert (db.fingerprint(), db.version(), db.last_change()) == (fp, v, last)
    tap(db, to=checkin.OUT)
    assert (db.fingerprint(), db.version(), db.last_change()) == (fp, v, last)
    db.conn.execute("UPDATE check_ins SET created_at = ?", ((NOW - timedelta(days=3)).isoformat(),))
    db.conn.commit()
    assert db.prune_check_ins() == 2
    assert (db.fingerprint(), db.version(), db.last_change()) == (fp, v, last)


def test_a_check_in_is_not_in_your_changes(tmp_path, clock):
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    db.add("assignments", PM, "Draft: Ash on a lesson", event_id="group", kind="staff", value="ash-ridge",
           status="draft", created_by_role=PM)
    ctx = context(db, PM)
    before = changes_view.lines_for(ctx, "Today", NOW + timedelta(minutes=10))
    assert len(before) == 1
    clock.now = NOW + timedelta(minutes=1)
    tap(db, PM, mine=())
    tap(db, PM, mine=(), kind=checkin.PARTICIPANT, lesson_key=LESSON, slot="1")
    after = changes_view.lines_for(ctx, "Today", NOW + timedelta(minutes=10))
    assert [r["summary"] for r in after] == [r["summary"] for r in before]
    assert "check_ins" in assign.TABLE_WORDS and "check_ins" in store.QUIET_TABLES


# ---------------------------------------------------------------------------
# Kept two days
# ---------------------------------------------------------------------------
def test_old_check_ins_are_cleared(db, clock):
    tap(db)
    tap(db, slot="bay-cedar")
    tap(db, slot="cole-drift", day=DAY - timedelta(days=1))
    # One written three days ago, one just before yesterday's midnight, one yesterday morning.
    db.conn.execute("UPDATE check_ins SET created_at = ? WHERE slot = 'ash-ridge'",
                    ((NOW - timedelta(days=3)).isoformat(),))
    db.conn.execute("UPDATE check_ins SET created_at = ? WHERE slot = 'bay-cedar'", ("2026-12-14T23:59:00",))
    db.conn.execute("UPDATE check_ins SET created_at = ? WHERE slot = 'cole-drift'", ("2026-12-15T08:00:00",))
    db.conn.commit()
    lines = len(log(db))
    assert db.prune_check_ins() == 2
    assert list(db.rows("check_ins")["slot"]) == ["cole-drift"]  # yesterday's stays (KEEP_DAYS 2)
    cleared = log(db).iloc[-1]
    assert len(log(db)) == lines + 1
    assert (cleared["role"], cleared["action"], cleared["table_name"]) == ("Roundup", "removed", "check_ins")
    assert cleared["summary"] == "Cleared 2 check-ins older than 2 days" and int(cleared["by_admin"]) == 0
    assert db.prune_check_ins() == 0 and len(log(db)) == lines + 1  # nothing more to clear, no line


def test_a_check_in_and_opening_the_store_clear_old_ones(tmp_path, clock):
    db = Store.open("real", tmp_path)
    tap(db)
    db.conn.execute("UPDATE check_ins SET created_at = ?", ((NOW - timedelta(days=5)).isoformat(),))
    db.conn.commit()
    tap(db, slot="bay-cedar")
    assert list(db.rows("check_ins")["slot"]) == ["bay-cedar"]
    db.conn.execute("UPDATE check_ins SET created_at = ?", ((NOW - timedelta(days=5)).isoformat(),))
    db.conn.commit()
    again = Store.open("real", tmp_path)  # a store left untouched still forgets them
    assert again.rows("check_ins").empty


def test_an_admin_set_off_clearing_is_still_roundups(tmp_path, clock):
    db = Store.open("real", tmp_path)
    tap(db)
    db.conn.execute("UPDATE check_ins SET created_at = ?", ((NOW - timedelta(days=5)).isoformat(),))
    db.conn.commit()
    from roundup import ui
    tap(ui.admin_store(db), slot="bay-cedar")
    lines = log(db)
    cleared = lines[lines["role"] == "Roundup"].iloc[0]
    assert int(cleared["by_admin"]) == 0 and "(admin)" not in cleared["summary"]
    assert int(lines.iloc[-1]["by_admin"]) == 1


def test_keep_days_reads_the_setting():
    assert checkin.KEEP_DAYS == C.CHECKIN_KEEP_DAYS == 2
    assert checkin.REFRESH_SECONDS == C.CHECKIN_REFRESH_SECONDS == 30
    assert C.SKI_DESK_FILLS == ()
    assert isinstance(DAY, date)
