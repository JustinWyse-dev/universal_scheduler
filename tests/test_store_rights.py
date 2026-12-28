"""The store's own checks and records: a program manager's yes or no on someone's availability stops at My programs
in the store itself, a review keeps what its reviewer saw in a column of its own, the audit log says in a column of
its own when an admin made a change, and a store file made by an older Roundup keeps working.

Invented people and hits only; a real-mode store is opened in a temporary folder, never data/raw/."""
from __future__ import annotations

import sqlite3
from datetime import date

import pandas as pd
import pytest

from roundup import avail, fixes, planning, rules, rulesettings, store, ui
from roundup import config as C
from roundup.store import NotAllowed, Store

from .conftest import MON, ev, events, person, resources_df, staff_df

PM, STAFF, LEAD, VOL = "Program manager", "Staff member", "Leadership", "Volunteer"
WEEK = (date(2026, 12, 7), date(2026, 12, 13))
NEXT = date(2027, 1, 4)  # a Monday


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def people() -> pd.DataFrame:
    """Two Recreation instructors, one in Equestrian and a volunteer (all invented)."""
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("cy-dune", name="Cy Dune", department="Equestrian"),
                    person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))


def asks_off(db: Store, who: str, day: date) -> int:
    return db.propose_availability(STAFF, who, who, "Asked for time off", "availability_exceptions", day=day,
                                   kind="off")


def written(db: Store) -> tuple[int, int]:
    return db.version(), len(db.rows("audit_log"))


# ---------------------------------------------------------------------------
# A program manager decides only for the people in My programs, in the store itself
# ---------------------------------------------------------------------------
def test_a_program_manager_decides_only_for_the_people_in_my_programs():
    db, staff = fresh(), people()
    recreation = avail.team(staff, ["Recreation"])  # whom To approve shows a Recreation manager
    bay = asks_off(db, "bay-cedar", date(2027, 1, 12))
    cy = asks_off(db, "cy-dune", date(2027, 1, 13))
    hours = db.propose_availability(STAFF, "cy-dune", "cy-dune", "Tuesdays", "availability_patterns", weekday=1,
                                    start_time="08:00", end_time="12:00", effective_from=NEXT)
    before = written(db)
    for table, row_id in (("availability_exceptions", cy), ("availability_patterns", hours)):
        for yes in (True, False):  # neither Approve nor Decline
            with pytest.raises(NotAllowed, match="^Not in My programs: their own program manager"):
                db.decide(table, row_id, PM, yes, "Approved: invented", team=recreation)
            assert db.get(table, row_id)["status"] == "proposed"
    assert written(db) == before  # refused before anything was written, the audit log included
    db.decide("availability_exceptions", bay, PM, True, "Approved: Bay's day off", team=recreation)
    assert db.get("availability_exceptions", bay)["status"] == "approved"
    # Their own program's manager decides it, as does a manager with no programs picked (avail.team: None).
    db.decide("availability_exceptions", cy, PM, False, "Declined", team=avail.team(staff, ["Equestrian"]))
    assert db.get("availability_exceptions", cy)["status"] == "declined"
    db.decide("availability_patterns", hours, PM, True, "Approved", team=avail.team(staff, []))
    assert db.get("availability_patterns", hours)["status"] == "approved"
    # Leadership decides for anyone (Dec 21, 2026), whatever it is passed; the right to approve comes first.
    gone = asks_off(db, "gone-away", date(2027, 1, 14))  # no longer on the staff list: in nobody's programs
    with pytest.raises(NotAllowed, match="Not in My programs"):
        db.decide("availability_exceptions", gone, PM, True, "Approved", team=recreation)
    db.decide("availability_exceptions", gone, LEAD, True, "Approved", team=recreation)
    assert db.get("availability_exceptions", gone)["status"] == "approved"
    ash = asks_off(db, "ash-ridge", date(2027, 1, 15))
    with pytest.raises(NotAllowed, match="can't approve availability"):
        db.decide("availability_exceptions", ash, STAFF, True, "Approved", team=recreation)


def test_a_week_sent_is_decided_only_by_a_manager_of_that_persons_program():
    db, staff = fresh(), people()
    week = db.submit_availability(STAFF, "cy-dune", "cy-dune", spans=[(0, "08:00", "12:00")],
                                  off_days=[date(2027, 1, 11)], effective_from=NEXT, summary="Mon: mornings")
    before = written(db)
    for yes in (True, False):
        with pytest.raises(NotAllowed, match="^Not in My programs"):
            db.decide_submission(week, PM, yes, "Approved: invented", team=avail.team(staff, ["Recreation"]))
    plans = planning.Plans.from_store(db)
    assert set(plans.availability_patterns["status"]) == set(plans.availability_exceptions["status"]) == {"proposed"}
    assert db.get("availability_responses", week)["status"] == "proposed" and written(db) == before
    db.decide_submission(week, PM, True, "Approved: Cy's week", team=avail.team(staff, ["Equestrian"]))
    plans = planning.Plans.from_store(db)
    assert set(plans.availability_patterns["status"]) == set(plans.availability_exceptions["status"]) == {"approved"}
    # What needs nobody's yes still counts at once: a volunteer's own week (store.SELF_APPROVED).
    vol = db.submit_availability(VOL, "dee-fern", "dee-fern", spans=[(5, "09:00", "12:00")], off_days=[],
                                 effective_from=NEXT)
    assert db.get("availability_responses", vol)["status"] == "approved"


def test_the_store_refuses_exactly_what_the_page_never_offers():
    """Team availability and Assignments show Approve and Decline when the role may approve and the person is in My
    programs (avail.may_approve on avail.team). The store's own rule is the same one, for every role and pick."""
    staff = people()
    picks = ([], ["Recreation"], ["Equestrian"], ["Recreation", "Equestrian"], ["Volunteers"])
    for role in C.VIEW_ROLES:
        for programs in picks:
            team = avail.team(staff, ui.View(role=role, departments=list(programs)).programs)
            for sid in [*staff["staff_id"], "gone-away"]:
                shown = store.can(role, "approve") and avail.may_approve(sid, team)
                assert store.decides_for(role, sid, team) == shown, (role, programs, sid)


# ---------------------------------------------------------------------------
# A review keeps what its reviewer saw in a column of its own
# ---------------------------------------------------------------------------
def _shifts(staff_id: str, hours_per_day: int) -> pd.DataFrame:
    """Five shifts of `hours_per_day` hours in the week of Mon Dec 7, 2026."""
    rows = []
    for i in range(5):
        d = (pd.Timestamp(MON) + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        end = pd.Timestamp(f"{d} 08:00") + pd.Timedelta(hours=hours_per_day)
        rows.append(ev("Shift", start=f"{d} 08:00", end=str(end), event_type="staff shift", code="", staff=[staff_id]))
    return events(*rows)


def _hours_hit(hours_per_day: int) -> tuple[pd.DataFrame, dict]:
    found = rules.run_all_checks(_shifts("gf", hours_per_day), staff_df(person("gf", role="group facilitator")),
                                 resources_df(), WEEK)
    return found, found[found["rule_id"] == "weekly_hours"].iloc[0].to_dict()


def _double_hit() -> tuple[pd.DataFrame, dict]:
    found = rules.run_all_checks(events(ev("AR - Sample Club", staff=["sam"], event_id="a"),
                                        ev("FTB - Sample Group", staff=["sam"], event_id="b")),
                                 staff_df(person("sam")), resources_df())
    return found, found[found["rule_id"] == "staff_double_booked"].iloc[0].to_dict()


def _row(found: pd.DataFrame, reviews: pd.DataFrame, key: str) -> pd.Series:
    return rulesettings.apply_reviews(found, reviews).set_index("key").loc[key]


def test_a_review_keeps_what_its_reviewer_saw_in_its_own_column():
    found, hit = _hours_hit(9)  # 45 hours: over 41
    db = fresh()
    rid = rulesettings.review(db, LEAD, hit, "not_a_problem", "Fine as booked")
    row = db.get("reviews", rid)
    assert (row["violation_key"], row["fingerprint"]) == (hit["key"], rulesettings.fingerprint(hit))
    reviews = planning.Plans.from_store(db).reviews
    assert _row(found, reviews, hit["key"])["severity"] == "cleared"
    # The key alone now finds it, as the rules read reviews (rules.apply_reviews), not only through split_key.
    assert rules.apply_reviews(found, reviews).set_index("key").loc[hit["key"], "severity"] == "cleared"
    # 50 hours in the same week (the same key): the reviewer saw 45, so the hit counts again.
    later, _ = _hours_hit(10)
    changed = _row(later, reviews, hit["key"])
    assert (changed["severity"], changed["review_state"]) == ("conflict", rulesettings.CHANGED)
    assert rulesettings.reopen(db, LEAD, hit, "conflict") == 1


def test_a_review_written_the_old_way_lands_in_its_columns():
    """Code from before the column kept the fingerprint after the key ("<key>|fp=<12 hex>"). However a review
    comes in (added, changed, or in a seed), the store keeps the key and the fingerprint in their own columns."""
    db, mark = fresh(), "|fp="
    review = dict(rule_id="staff_double_booked", state="in_hand", reviewed_by_role=PM, status="active")
    rid = db.add("reviews", PM, "In hand: invented", violation_key=f"k1{mark}0123456789ab", **review)
    assert (db.get("reviews", rid)["violation_key"], db.get("reviews", rid)["fingerprint"]) == ("k1", "0123456789ab")
    db.update("reviews", rid, PM, "Invented for a test", violation_key=f"k1{mark}{'f' * 12}")
    assert (db.get("reviews", rid)["violation_key"], db.get("reviews", rid)["fingerprint"]) == ("k1", "f" * 12)
    # A fingerprint given for its column wins; a key with nothing like a fingerprint after it is kept whole.
    two = db.add("reviews", PM, "In hand", violation_key=f"k2{mark}0123456789ab", fingerprint="a" * 12, **review)
    assert (db.get("reviews", two)["violation_key"], db.get("reviews", two)["fingerprint"]) == ("k2", "a" * 12)
    for key in ("k3", f"k3{mark}0123456789AB", f"k3{mark}0123456789a", f"k3{mark}0123456789abc"):
        got = db.get("reviews", db.add("reviews", PM, "In hand", violation_key=key, **review))
        assert got["violation_key"] == key and not got["fingerprint"], key
    db.load_seed({"reviews": [{**review, "violation_key": f"k4{mark}{'b' * 12}"}]})
    seeded = db.rows("reviews").iloc[-1]
    assert (seeded["violation_key"], seeded["fingerprint"]) == ("k4", "b" * 12)


def test_the_store_reads_the_old_form_as_rulesettings_does():
    mark = rulesettings.FP_MARK
    for stored in (None, float("nan"), "", "k", f"k{mark}0123456789ab", f"a{mark}0123456789ab{mark}ba9876543210",
                   f"k{mark}0123456789AB", f"k{mark}0123456789a", f"k{mark}0123456789abc", f"{mark}0123456789ab",
                   f"k{mark}0123456789ab\n", f"k{mark}"):
        assert store._split_old_key(stored) == rulesettings.split_key(stored), repr(stored)


def _groups(hours_per_day: int) -> pd.DataFrame:
    """Five group bookings of `hours_per_day` hours for one group facilitator, in the week of Mon Dec 7, 2026."""
    rows = []
    for i in range(5):
        start = pd.Timestamp(f"2026-12-{7 + i:02d} 08:00")
        rows.append(ev(f"GM - Sample Group {i}", start=str(start), end=str(start + pd.Timedelta(hours=hours_per_day)),
                       event_type="group", code="GM", staff=["gf"], event_id=f"g{i}"))
    return events(*rows)


def test_a_trial_reads_a_review_as_the_page_does():
    """A review's key is now the hit's own, so the rules over a trial week (planning.Trial: Ways to fix it, the
    Assign form's preview) find it by its key. They must also see what the page sees: a hit changed since its
    review counts again. Otherwise Ways to fix it says moving one booking settles a week still over the limit."""
    staff = staff_df(person("gf", role="group facilitator"), person("gh", role="group facilitator"))
    seen = rules.run_all_checks(_groups(9), staff, resources_df(), WEEK)  # 45 hours, said to be not a problem
    db = fresh()
    rulesettings.review(db, LEAD, seen[seen["rule_id"] == "weekly_hours"].iloc[0].to_dict(), "not_a_problem",
                        "Fine as booked")
    plans = planning.Plans.from_store(db)
    week = _groups(12)  # 60 hours now
    page = rulesettings.apply_reviews(rules.run_all_checks(week, staff, resources_df(), WEEK), plans.reviews)
    v = page[page["rule_id"] == "weekly_hours"].iloc[0].to_dict()
    assert (v["severity"], v["review_state"]) == ("conflict", rulesettings.CHANGED)
    before = planning.Trial(week, staff, resources_df(), plans, WEEK[0]).before
    assert list(before.loc[before["rule_id"] == "weekly_hours", "severity"]) == ["conflict"]
    # Giving away one 12-hour booking leaves 48 hours, still over 41: no fix settles it on its own.
    found, _ = fixes.options(v, week, staff, resources_df(), plans)
    assert found and not any(f.solves for f in found)


# ---------------------------------------------------------------------------
# The audit log says, in a column of its own, when an admin made a change
# ---------------------------------------------------------------------------
class AsAdmin(Store):
    """The store as an admin writes to it: what ui.AdminStore declares."""
    BY_ADMIN = True


def _as_admin(db: Store) -> Store:
    face = AsAdmin.__new__(AsAdmin)
    face.__dict__ = db.__dict__  # one store, as ui.admin_store makes it
    return face


def test_an_admins_change_is_marked_in_the_logs_own_column():
    db = fresh()
    face = _as_admin(db)
    duty = dict(kind="barn", day="2026-12-09", start_time="08:00", end_time="09:00")
    face.add("duties", PM, "Added Barn chores, Wed Dec 9", title="Barn chores", **duty)
    db.add("duties", PM, "Added Opening, Wed Dec 9", title="Opening", **duty)
    log = db.rows("audit_log")
    assert list(log["by_admin"]) == [1, 0] and list(log["role"]) == [PM, PM]  # still the role viewed as
    assert list(log["summary"]) == ["Added Barn chores, Wed Dec 9", "Added Opening, Wed Dec 9"]  # the store adds no words
    # Every kind of write lands through the one audit line: a decision, a shift answer, an offer.
    rid = asks_off(db, "bay-cedar", date(2027, 1, 12))
    face.decide("availability_exceptions", rid, LEAD, True, "Approved: invented")
    face.confirm_shift(PM, "", "bay-cedar", "e1", store.CONFIRMED)
    face.offer_shift(PM, "e2", "instructor", ["ash-ridge"])
    assert list(db.rows("audit_log")["by_admin"].tail(3)) == [1, 1, 1]
    assert db.rows("audit_log").iloc[-4]["by_admin"] == 0  # the staff member's own ask
    # The mark is the class's: set on the shared store it marks nothing, so an admin never marks everyone's changes.
    db.BY_ADMIN = True
    try:
        db.add("duties", PM, "Added Closing, Wed Dec 9", title="Closing", **duty)
    finally:
        del db.BY_ADMIN
    assert db.rows("audit_log").iloc[-1]["by_admin"] == 0


# ---------------------------------------------------------------------------
# A store file made by an older Roundup keeps working
# ---------------------------------------------------------------------------
# The two tables as the store made them before their new columns (reviews.fingerprint, audit_log.by_admin).
OLD_TABLES = (
    "CREATE TABLE reviews (id INTEGER PRIMARY KEY, violation_key TEXT NOT NULL, rule_id TEXT NOT NULL, state TEXT "
    "NOT NULL, reason TEXT, note TEXT, reviewed_by_role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', "
    "created_at TEXT NOT NULL)",
    "CREATE TABLE audit_log (id INTEGER PRIMARY KEY, at TEXT NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL, "
    "table_name TEXT NOT NULL, record_id INTEGER, summary TEXT)",
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)",
)


def _older_file(folder, hours_hit: dict, double_hit: dict) -> None:
    """A store file as an older Roundup left it: a review saved with its fingerprint after its key, one saved before
    fingerprints, and two audit lines, one of them an admin's (marked only in its words)."""
    conn = sqlite3.connect(folder / store.DB_FILE)
    for sql in OLD_TABLES:
        conn.execute(sql)
    conn.execute("INSERT INTO meta VALUES ('version', '7')")
    rows = ((f"{hours_hit['key']}{rulesettings.FP_MARK}{rulesettings.fingerprint(hours_hit)}", "weekly_hours", LEAD),
            (double_hit["key"], "staff_double_booked", PM))
    for key, rule_id, role in rows:
        conn.execute("INSERT INTO reviews (violation_key, rule_id, state, reason, note, reviewed_by_role, status, "
                     "created_at) VALUES (?, ?, 'not_a_problem', 'Fine as booked', '', ?, 'active', "
                     "'2026-12-08T09:00:00')", (key, rule_id, role))
    for summary in ("Not a problem: Weekly hours (Mon Dec 7) (admin)", "Not a problem: Staff double-booked"):
        conn.execute("INSERT INTO audit_log (at, role, action, table_name, record_id, summary) VALUES "
                     "('2026-12-08T09:00:00', 'Leadership', 'added', 'reviews', 1, ?)", (summary,))
    conn.commit()
    conn.close()


def test_an_older_store_file_keeps_working(tmp_path):
    found, hit = _hours_hit(9)
    doubled, other = _double_hit()
    _older_file(tmp_path, hit, other)
    db = Store.open("real", tmp_path)
    assert {"fingerprint"} <= set(db.rows("reviews").columns) and {"by_admin"} <= set(db.rows("audit_log").columns)
    # Its reviews read as new ones do: the fingerprint moved to its column, the plain key kept as it was.
    reviews = db.rows("reviews")
    assert list(reviews["violation_key"]) == [hit["key"], other["key"]]
    assert reviews.iloc[0]["fingerprint"] == rulesettings.fingerprint(hit) and not reviews.iloc[1]["fingerprint"]
    assert db.version() == 8  # moved once, so every worker reads its plans again
    plans = planning.Plans.from_store(db)
    assert _row(found, plans.reviews, hit["key"])["severity"] == "cleared"
    assert _row(doubled, plans.reviews, other["key"])["severity"] == "cleared"  # saved before fingerprints: applies
    later, _ = _hours_hit(10)
    assert _row(later, plans.reviews, hit["key"])["review_state"] == rulesettings.CHANGED
    # Its log keeps every line. An old line's admin mark was only its words, never proof: not filled in.
    log = db.rows("audit_log")
    assert len(log) == 2 and log["by_admin"].isna().all()
    assert rulesettings.reopen(db, LEAD, hit, "conflict") == 1
    assert db.rows("audit_log").iloc[-1]["by_admin"] == 0
    # Opened again (another worker, the next start), nothing moves twice.
    version = db.version()
    again = Store.open("real", tmp_path)
    assert again.version() == version and list(again.rows("reviews")["violation_key"]) == [hit["key"], other["key"]]


def test_an_older_store_file_opens_with_the_privacy_table(tmp_path):
    """privacy_settings (w12-privacy) is new: a file from before it gets it when it opens, and its settings read
    back through the plans as privacy.settings_of reads them."""
    from roundup import privacy
    conn = sqlite3.connect(tmp_path / store.DB_FILE)
    for sql in OLD_TABLES:
        conn.execute(sql)
    conn.execute("INSERT INTO meta VALUES ('version', '7')")
    conn.commit()
    conn.close()
    db = Store.open("real", tmp_path)
    assert db.rows("privacy_settings").empty
    assert set(store.columns("privacy_settings")) == {"id", *privacy.COLUMNS}
    assert privacy.settings_of(planning.Plans.from_store(db), "Equestrian") == privacy.DEFAULTS
    db.set_privacy(LEAD, "Equestrian", "coworkers", False)
    again = Store.open("real", tmp_path)  # another worker, the next start
    assert privacy.settings_of(planning.Plans.from_store(again), "Equestrian")["coworkers"] is False


class _Behind:
    """A worker's connection that read the table list just before another worker added the new column."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip() == "PRAGMA table_info(audit_log)":
            return [r for r in self._conn.execute(sql, *args).fetchall() if r[1] != "by_admin"]
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_two_workers_opening_an_older_file_at_once_both_open_it(tmp_path):
    _, hit = _hours_hit(9)
    _, other = _double_hit()
    _older_file(tmp_path, hit, other)
    first = Store.open("real", tmp_path)  # adds the new columns
    path = tmp_path / store.DB_FILE
    second = Store(_Behind(sqlite3.connect(path, check_same_thread=False)), "real", path)
    second._create()  # looked before the column was there, adds it after: no error
    second.add("duties", PM, "Added Opening, Wed Dec 9", title="Opening", kind="opening", day="2026-12-09",
               start_time="07:30", end_time="08:00")
    assert first.rows("audit_log").iloc[-1]["by_admin"] == 0 and first.version() == second.version()


# ---------------------------------------------------------------------------
# Undo goes through the same rights (Wave 17): a role takes back only what it may change, its own changes only
# ---------------------------------------------------------------------------
def test_undo_checks_the_rights_of_the_role_that_asks():
    db = fresh()
    rid = db.add("assignments", PM, "Draft: someone on a group", event_id="g", kind="staff", value="s1",
                 status="draft", created_by_role=PM)
    line = int(db.rows("audit_log").iloc[-1]["id"])
    for role in ("Lodge & operations", "Group reservations", STAFF, VOL):
        with pytest.raises(NotAllowed):
            db.undo(role, line)
    assert db.get("assignments", rid) is not None
    db.undo(PM, line)
    assert db.get("assignments", rid) is None


def test_a_volunteer_spot_offered_by_the_volunteer_team_is_taken_back_only_by_it():
    db = fresh()
    batch = db.sign_off("Volunteer team", "g", ["v1", "v2"])
    line = int(db.rows("audit_log", table_name="shift_offers").iloc[-1]["id"])
    with pytest.raises(NotAllowed):
        db.undo(PM, line)
    db.undo("Volunteer team", line)
    assert set(db.rows("shift_offers", batch=batch)["status"]) == {store.OFFER_WITHDRAWN}


def test_an_admins_undo_is_marked_as_an_admins():
    db = fresh()
    face = ui.admin_store(db)
    face.add("assignments", PM, "Draft: someone on a group", event_id="g", kind="staff", value="s1", status="draft",
             created_by_role=PM)
    face.undo(PM, int(db.rows("audit_log").iloc[-1]["id"]))
    last = db.rows("audit_log").iloc[-1]
    assert last["action"] == store.UNDONE and int(last["by_admin"]) == 1


# ---------------------------------------------------------------------------
# Lodge & operations moves a booking to another room or vehicle (right "places"), and nothing else
# ---------------------------------------------------------------------------
def test_lodge_moves_a_room_or_vehicle_published_at_once_and_group_reservations_may_not():
    db = fresh()
    row_id = db.move_place("Lodge & operations", "e-trip", "vehicle", "V12", "B05", summary="Sample trip to Van 12")
    row = db.get("assignments", row_id)
    assert row["status"] == store.PUBLISHED and row["created_by_role"] == "Lodge & operations"
    assert db.rows("audit_log").iloc[-1]["role"] == "Lodge & operations"
    with pytest.raises(NotAllowed, match="room or vehicle only"):
        db.move_place("Lodge & operations", "e-trip", "staff", "ash-ridge")
    before = written(db)
    with pytest.raises(NotAllowed):
        db.move_place("Group reservations", "e-trip", "room", "MPR3", "MPR2")
    assert written(db) == before
    # A program manager's move is a draft until published; Leadership's is published at once.
    assert db.get("assignments", db.move_place(PM, "e-trip", "room", "MPR3", "MPR2"))["status"] == store.DRAFT
    assert db.get("assignments", db.move_place(LEAD, "e-trip", "room", "MPR3", "MPR2"))["status"] == store.PUBLISHED


def test_lodge_takes_back_its_own_move_through_undo_and_never_someone_put_on_a_booking():
    """Your changes' and Details' Undo (Store.undo, W17) take back a move Lodge & operations made (right "places"),
    as the pop-up's own Undo does; an assignment of a person stays out of its reach."""
    db = fresh()
    row_id = db.move_place("Lodge & operations", "e-trip", "vehicle", "V12", "B05", summary="Sample trip to Van 12")
    line = int(db.rows("audit_log").iloc[-1]["id"])
    assert db.rows("audit_log").iloc[-1]["batch"]  # one click, one change
    db.undo("Lodge & operations", line)
    assert db.get("assignments", row_id) is None
    staff = db.add("assignments", PM, "Someone on a group", event_id="g", kind="staff", value="s1",
                   status="published", created_by_role=PM)
    with pytest.raises(NotAllowed):
        db.remove("assignments", staff, "Lodge & operations", "Undone: someone on a group")
    assert db.get("assignments", staff) is not None
