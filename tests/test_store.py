"""Phase 4: Roundup's own store, its plans laid over the schedule, and the checks that read them.
Invented data only; the real-mode store is opened in a temporary folder, never data/raw/."""
from __future__ import annotations

import threading
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import needs, planning, readiness, rules, sample_store, store
from roundup.store import NotAllowed, Store

from .conftest import WED, ev, events, person, resources_df, staff_df

PM, STAFF, LEAD = "Program manager", "Staff member", "Leadership"


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


# ---------------------------------------------------------------------------
# The store: rights, audit log, version
# ---------------------------------------------------------------------------
def test_every_write_checks_the_role_and_lands_in_the_audit_log():
    db = fresh()
    v0 = db.version()
    new = db.add("assignments", PM, "Draft: Pat on a lesson", event_id="e1", kind="staff", value="pat",
                 status="draft", created_by_role=PM)
    assert db.version() == v0 + 1
    log = db.rows("audit_log")
    assert list(log["action"]) == ["added"] and log.iloc[0]["role"] == PM and log.iloc[0]["record_id"] == new
    with pytest.raises(NotAllowed):
        db.add("assignments", STAFF, "nope", event_id="e1", kind="staff", value="pat")
    with pytest.raises(NotAllowed):
        db.remove("assignments", new, "Lodge & operations", "nope")
    assert len(db.rows("assignments")) == 1 and len(db.rows("audit_log")) == 1
    db.publish(PM, "assignments", [new], "Published")
    assert db.get("assignments", new)["status"] == "published"
    with pytest.raises(NotAllowed):
        db.publish("Volunteer team", "assignments", [new], "nope")


def test_rights_follow_the_brief():
    assert store.can(PM, "publish") and store.can(PM, "approve") and store.can(PM, "horses")
    assert store.can(STAFF, "own_availability") and not store.can(STAFF, "assignments")
    assert store.can("Volunteer team", "volunteer_needs") and not store.can("Volunteer team", "publish")
    # Conflicts are reviewed on the Conflicts page by the roles that run what they are about (which rules
    # and hits each may act on is narrower: roundup/rulesettings.py). Reviewing never lets a role plan or
    # publish (Leadership plans because it may, below); the TV display still changes nothing.
    for role in ("Lodge & operations", "Group reservations"):
        assert store.can(role, "review") and not store.can(role, "assignments") and not store.can(role, "publish")
    assert store.can(LEAD, "review")
    assert not store.can_edit_anything(C.DISPLAY_ROLE)
    assert set(store.RIGHTS) == set(C.VIEW_ROLES)


def test_leadership_assigns_and_fixes_like_a_program_manager_and_its_word_is_final():
    """The owner, Dec 21, 2026: Leadership assigns instructors and fixes problems the way a program manager does,
    for every program, and what it does takes effect at once. The import files, instructor levels and
    availability requests stay with the program managers."""
    for right in ("assignments", "duties", "availability", "approve", "horses", "volunteer_needs", "publish",
                  "confirmations", "offers", "review", "rules", "overrides"):
        assert store.can(LEAD, right) and store.can(PM, right), right
    for right in ("exports", "export_gomeddo", "change_requests", "levels", "requests"):
        assert store.can(PM, right) and not store.can(LEAD, right), right
    assert all(store.can_offer(LEAD, k) for k in store.OFFER_KINDS)
    # Its fixes go out at once; a program manager's stay drafts until they publish them. Nobody else's do.
    assert store.publishes_at_once(LEAD)
    assert not any(store.publishes_at_once(r) for r in C.VIEW_ROLES if r != LEAD)
    # Every change is still checked and logged as Leadership's.
    db = fresh()
    new = db.add("assignments", LEAD, "Draft: Pat on a lesson", event_id="e1", kind="staff", value="pat",
                 status="draft", created_by_role=LEAD)
    db.publish(LEAD, "assignments", [new], "Published: Pat on a lesson")
    assert db.get("assignments", new)["status"] == "published"
    log = db.rows("audit_log")
    assert list(log["role"]) == [LEAD, LEAD] and list(log["action"]) == ["added", "published"]


def test_every_table_names_its_salesforce_object_and_fields():
    for table, (sf_object, cols) in store.TABLES.items():
        assert sf_object.endswith("__c")
        assert all(field for _, _, field in cols)
    assert store.TABLES["change_requests"][0] == "Roundup_Change_Request__c"


def test_real_mode_keeps_one_file_in_the_folder_given(tmp_path):
    db = Store.open("real", tmp_path)
    db.add("horses", PM, "Horse Comet", name="Comet", status="active", daily_limit=3, weekly_limit=12)
    again = Store.open("real", tmp_path)
    assert list(again.rows("horses")["name"]) == ["Comet"]
    assert (tmp_path / store.DB_FILE).exists()


def test_fingerprint_changes_with_the_plans():
    db = fresh()
    before = db.fingerprint()
    db.add("duties", PM, "Barn", title="Barn chores", kind="barn", day=WED, start_time="07:30", end_time="09:00",
           status="draft")
    assert db.fingerprint() != before


# ---------------------------------------------------------------------------
# Availability: proposals, approval, time off (never a reason)
# ---------------------------------------------------------------------------
def test_a_staff_member_proposes_only_their_own_availability():
    db = fresh()
    rid = db.propose_availability(STAFF, "pat", "pat", "Asked for time off", "availability_exceptions",
                                  day=WED, kind="off")
    assert db.get("availability_exceptions", rid)["status"] == "proposed"
    with pytest.raises(NotAllowed):
        db.propose_availability(STAFF, "pat", "sam", "nope", "availability_exceptions", day=WED, kind="off")
    with pytest.raises(NotAllowed):
        db.decide("availability_exceptions", rid, STAFF, True, "nope")
    db.decide("availability_exceptions", rid, PM, True, "Approved")
    assert db.get("availability_exceptions", rid)["status"] == "approved"
    mgr = db.propose_availability(PM, "", "sam", "Added", "availability_exceptions", day=WED, kind="off")
    assert db.get("availability_exceptions", mgr)["status"] == "approved"
    assert "reason" not in store.columns("availability_exceptions")


def test_approving_new_weekly_hours_ends_the_old_ones_the_day_before():
    db = fresh()
    old = db.propose_availability(PM, "", "pat", "Set", "availability_patterns", weekday=1, start_time="08:00",
                                  end_time="16:00", effective_from="2026-11-01")
    new = db.propose_availability(STAFF, "pat", "pat", "Proposed", "availability_patterns", weekday=1,
                                  start_time="10:00", end_time="18:00", effective_from="2027-01-05")
    db.decide("availability_patterns", new, PM, True, "Approved")
    assert db.get("availability_patterns", old)["effective_to"] == "2027-01-04"
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "pat", date(2026, 12, 29))[0][0].hour == 8   # a Tuesday before
    assert planning.hours_on(plans, "pat", date(2027, 1, 5))[0][0].hour == 10    # the first Tuesday after
    assert planning.hours_on(plans, "pat", date(2027, 1, 6)) == []               # Wednesdays: not working
    assert planning.hours_on(plans, "sam", date(2027, 1, 5)) is None             # nothing on file
    assert planning.pattern_text(plans, "pat", date(2026, 12, 1)) == {1: "8:00 AM–4:00 PM"}


def test_time_off_cuts_the_day_and_extra_days_add_one():
    pats = pd.DataFrame([{"id": 1, "staff_id": "pat", "weekday": 2, "start_time": "08:00", "end_time": "17:00",
                          "effective_from": "2026-01-01", "effective_to": None, "status": "approved"}])
    exc = pd.DataFrame([
        {"id": 1, "staff_id": "pat", "day": WED, "start_time": "12:00", "end_time": "13:00", "kind": "off",
         "status": "approved"},
        {"id": 2, "staff_id": "pat", "day": "2026-12-12", "start_time": None, "end_time": None, "kind": "extra",
         "status": "approved"},
        {"id": 3, "staff_id": "pat", "day": "2026-12-16", "start_time": None, "end_time": None, "kind": "off",
         "status": "proposed"}])
    plans = planning.Plans(availability_patterns=pats, availability_exceptions=exc)
    spans = planning.hours_on(plans, "pat", date(2026, 12, 9))
    assert [(a.hour, b.hour) for a, b in spans] == [(8, 12), (13, 17)]
    assert planning.hours_on(plans, "pat", date(2026, 12, 12))  # a Saturday, but an extra day
    assert planning.hours_on(plans, "pat", date(2026, 12, 16)) != []  # time off only asked for: still working
    assert planning.available(plans, "pat", pd.Timestamp(f"{WED} 09:00"), pd.Timestamp(f"{WED} 11:00")) is True
    assert planning.available(plans, "pat", pd.Timestamp(f"{WED} 11:30"), pd.Timestamp(f"{WED} 12:30")) is False


# ---------------------------------------------------------------------------
# Plans in the schedule
# ---------------------------------------------------------------------------
def _plans(**frames) -> planning.Plans:
    return planning.Plans(**{k: pd.DataFrame(v) for k, v in frames.items()})


def test_merge_adds_assignments_and_duties_and_marks_drafts():
    df = events(ev("Ski lesson · A.B.", source="ski_schedule", notes="NOT STAFFED: needs an instructor",
                   event_id="ski", staff_assigned=0),
                ev("AR - Demo Group", event_id="grp"))
    plans = _plans(
        assignments=[{"id": 1, "event_id": "ski", "kind": "staff", "value": "pat", "status": "published"},
                     {"id": 2, "event_id": "grp", "kind": "vehicle", "value": "V12", "status": "draft"},
                     {"id": 3, "event_id": "grp", "kind": "staff", "value": "sam", "status": "declined"}],
        duties=[{"id": 7, "title": "Barn chores", "kind": "barn", "department": "Equestrian", "day": WED,
                 "start_time": "07:30", "end_time": "09:00", "staff_id": "", "location": "Barn", "status": "draft"}])
    out = planning.merge(df, plans, staff_df(person("pat"), person("sam")))
    ski = out[out["event_id"] == "ski"].iloc[0]
    assert ski["staff"] == ["pat"] and "NOT STAFFED" not in ski["notes"] and ski["staff_assigned"] == 1
    assert not planning.is_draft(ski)
    grp = out[out["event_id"] == "grp"].iloc[0]
    assert grp["vehicles"] == ["V12"] and grp["staff"] == [] and planning.drafts_on(grp) == [("vehicle", "V12")]
    duty = out[out["event_id"] == "duty-7"].iloc[0]
    assert duty["source"] == "roundup" and planning.is_draft(duty) and "NOT STAFFED" in duty["notes"]
    assert duty["cals"][-1] == "staff"
    assert planning.draft_ids(out) == {"grp", "duty-7"}
    assert needs.open_needs(out).set_index("event_id").loc["duty-7", "kind"] == "staff"
    # A role that can't publish sees only what's published.
    pub = planning.merge(df, plans.published_only(), staff_df(person("pat")))
    assert "duty-7" not in set(pub["event_id"]) and pub.set_index("event_id").loc["grp", "vehicles"] == []


def test_a_draft_that_double_books_a_van_is_a_conflict_before_it_is_published():
    df = events(ev("AR - One", event_id="a", vehicles=["V12"]), ev("CY - Two", event_id="b"))
    plans = _plans(assignments=[{"id": 1, "event_id": "b", "kind": "vehicle", "value": "V12", "status": "draft"}])
    merged = planning.merge(df, plans)
    res = planning.resources_with(resources_df(("V12", "Van 12", "vehicle")), merged, plans)
    found = rules.run_all_checks(merged, staff_df(), res, plans=plans)
    hits = planning.draft_violations(found, merged)
    assert "vehicle_double_booked" in set(hits["rule_id"])
    mine = planning.caused_by(found, "b", "vehicle", "V12", {"V12": "Van 12"})
    assert list(mine["rule_id"]) == ["vehicle_double_booked"]
    assert planning.caused_by(found, "b", "staff", "pat").empty


def test_preview_says_what_an_assignment_would_break():
    df = events(ev("AR - Morning", event_id="a", staff=["pat"]), ev("AR - Other", event_id="b"))
    staff = staff_df(person("pat", name="Pat Example"))
    res = resources_df()
    clash = planning.preview(df, staff, res, planning.Plans(),
                             assignment={"event_id": "b", "kind": "staff", "value": "pat"})
    assert list(clash["rule_id"]) == ["staff_double_booked"]
    ok = planning.preview(df, staff, res, planning.Plans(),
                          assignment={"event_id": "b", "kind": "equipment", "value": "Bi-ski 3"})
    assert ok.empty


# ---------------------------------------------------------------------------
# The checks that read the plans
# ---------------------------------------------------------------------------
def test_time_off_is_a_conflict_and_outside_hours_a_check():
    df = events(ev("AR - Morning", start=f"{WED} 09:00", end=f"{WED} 10:00", staff=["pat"], event_id="a"),
                ev("AR - Evening", start=f"{WED} 18:00", end=f"{WED} 19:00", staff=["sam"], event_id="b"),
                ev("AR - Helper", start=f"{WED} 18:00", end=f"{WED} 19:00", staff=["vic"], event_id="c"))
    staff = staff_df(person("pat", name="Pat Example"), person("sam", name="Sam Example"),
                     person("vic", role="volunteer", name="Vic Example"))
    pats = [{"id": i, "staff_id": s, "weekday": 2, "start_time": "08:00", "end_time": "17:00",
             "effective_from": "2026-01-01", "effective_to": None, "status": "approved"}
            for i, s in enumerate(["pat", "sam", "vic"])]
    plans = _plans(availability_patterns=pats, availability_exceptions=[
        {"id": 1, "staff_id": "pat", "day": WED, "start_time": None, "end_time": None, "kind": "off",
         "status": "approved"}])
    found = {(v.rule_id, v.severity, v.subject) for v in rules.check_availability(df, staff, plans)}
    assert found == {("on_time_off", "conflict", "Pat Example"), ("outside_availability", "check", "Sam Example")}
    # Who's free leaves out people on time off and says who usually works then.
    free = needs.who_is_free(df, staff, pd.Timestamp(f"{WED} 13:00"), pd.Timestamp(f"{WED} 14:00"), plans=plans)
    assert "pat" not in set(free["staff_id"])
    assert free.set_index("staff_id").loc["sam", "usual"] == needs.USUAL_YES


def test_a_horse_out_or_over_its_limits_is_flagged():
    lessons = [ev(f"Lesson {i}", source="equestrian_schedule", event_type="session", equipment=["Comet"],
                  start=f"{WED} {9 + i:02d}:00", end=f"{WED} {9 + i:02d}:45", event_id=f"l{i}") for i in range(3)]
    df = events(*lessons, ev("Lesson out", source="equestrian_schedule", event_type="session",
                             equipment=["Dusty"], event_id="out"))
    res = resources_df(("Comet", "Comet", "horse"), ("Dusty", "Dusty", "horse"))
    plans = _plans(horses=[{"id": 1, "name": "Comet", "status": "active", "daily_limit": 2, "weekly_limit": 10}],
                   horse_unavailable=[{"id": 1, "horse": "Dusty", "first_day": WED, "last_day": WED,
                                       "reason": "Vet or farrier"}])
    found = rules.check_horses(df, res, plans)
    got = {(v.rule_id, v.severity, v.subject) for v in found}
    assert got == {("horse_work_limit", "check", "Comet"), ("horse_unavailable", "conflict", "Dusty")}
    assert planning.horse_out(plans, "Dusty", date(2026, 12, 9)) == "Vet or farrier"
    assert planning.horse_limits(plans, "Pepper") == (C.HORSE_DAILY_LIMIT, C.HORSE_WEEKLY_LIMIT)


def test_swapping_a_horse_on_a_lesson_named_for_initials_ends_with_one_period():
    """'Swap Pepper for another horse on Private lesson · M.S..' had two periods: a riding lesson's title ends in
    its rider's initials."""
    df = events(ev("Private lesson · M.S.", source="equestrian_schedule", event_type="session",
                   equipment=["Dusty"], event_id="out"))
    plans = _plans(horse_unavailable=[{"id": 1, "horse": "Dusty", "first_day": WED, "last_day": WED,
                                       "reason": "Vet or farrier"}])
    [hit] = [v for v in rules.check_horses(df, resources_df(("Dusty", "Dusty", "horse")), plans)
             if v.rule_id == "horse_unavailable"]
    assert hit.recommendation == "Swap Dusty for another horse on Private lesson · M.S."


def test_no_plans_means_no_new_checks(sample_snapshot):
    s = sample_snapshot
    base = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    again = rules.run_all_checks(s.events, s.staff, s.resources, s.window, plans=planning.Plans())
    assert len(base) == len(again)


# ---------------------------------------------------------------------------
# The sample seed
# ---------------------------------------------------------------------------
def test_the_sample_seed_plants_exactly_three_conflicts(sample_snapshot):
    s = sample_snapshot
    db = Store.open("sample")
    plans = planning.Plans.from_store(db)
    assert not plans.empty and len(db.rows("audit_log")) > 0
    merged = planning.merge(s.events, plans, s.staff)
    res = planning.resources_with(s.resources, merged, plans)
    base = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    found = rules.run_all_checks(merged, s.staff, res, s.window, plans=plans)
    new = found[~found["key"].isin(set(base["key"])) & (found["severity"] == "conflict")]
    assert sorted(new["rule_id"]) == ["horse_unavailable", "on_time_off", "vehicle_double_booked"]
    drafts = db.rows("assignments")
    van = drafts[drafts["status"] == "draft"].iloc[0]
    names = dict(zip(res["resource_id"], res["name"]))
    assert list(planning.caused_by(new, van["event_id"], van["kind"], van["value"], names)["rule_id"]) == \
        ["vehicle_double_booked"]
    # Proposals waiting for a manager (one by itself, and one sent availability week), and a draft duty that
    # still needs someone.
    pats = db.rows("availability_patterns")
    alone = pats["submission_id"].fillna("").astype(str) == ""
    assert ((pats["status"] == "proposed") & alone).sum() == 1
    assert (db.rows("availability_exceptions")["status"] == "proposed").sum() == 1
    answers = db.rows("availability_responses")
    assert (answers["status"] == "proposed").sum() == 1
    duties = db.rows("duties")
    assert ((duties["status"] == "draft") & (duties["staff_id"].fillna("") == "")).any()


def test_the_seeds_time_off_leaves_a_lesson_with_no_instructor(sample_snapshot):
    """The planted time off is for an instructor who teaches one lesson alone that Wednesday and nothing else:
    it reads "No instructor", on time off (roundup/away.py), and they stay on it (the planted conflict)."""
    s = sample_snapshot
    db = Store.open("sample")
    merged = planning.merge(s.events, planning.Plans.from_store(db), s.staff)
    off = db.rows("availability_exceptions")
    [(sid, day)] = off.loc[off["status"] == "approved", ["staff_id", "day"]].values.tolist()
    day = date.fromisoformat(str(day)[:10])
    theirs = merged[merged["staff"].apply(lambda people: sid in people) & (merged["start"].dt.date == day)
                    & ~merged["all_day"].astype(bool)]
    [row] = theirs.to_dict("records")
    vols = set(s.staff.loc[s.staff["role"] == "volunteer", "staff_id"])
    st = readiness.status_of(row, vols)
    assert (row["away"], [p for p in row["staff"] if p not in vols]) == ([sid], [sid])
    assert (st.key, st.detail) == (readiness.NO_INSTRUCTOR, "The instructor on it is on time off.")
    assert day.weekday() == 2 and row["department"] == "Recreation"


def test_the_seed_file_is_what_build_seed_makes(sample_snapshot, tmp_path):
    s = sample_snapshot
    built = sample_store.build_seed(s.events, s.staff, s.window)
    import json
    committed = json.loads((C.SAMPLE_DIR / store.SEED_FILE).read_text(encoding="utf-8"))
    assert {k: len(v) for k, v in built.items()} == {k: len(v) for k, v in committed.items()}
    # Never a reason for time off, never contact details.
    text = json.dumps(committed).lower()
    assert "@" not in text and "reason" not in json.dumps(committed["availability_exceptions"])


def test_the_seeds_answers_and_published_plans_are_dated_before_the_sample_clock(sample_snapshot):
    """Nobody answers or publishes after the sample's clock. A world plants in the week after today's
    (sampleshift.seed_file) and is "as of" midnight today, so a "can't make it" stamped in the planted week was a
    shift answer from the future: every answer, and every published plan (its "Changed in Roundup" mark says when),
    is stamped before that week's Monday, the earliest a world's "as of" can be. Each assignment's line names it."""
    from datetime import datetime, time, timedelta
    s = sample_snapshot
    for week in (sample_store.WEEK - timedelta(days=7), sample_store.WEEK):  # the sample's two template weeks
        seed = sample_store.build_seed(s.events, s.staff, s.window, week=week)
        clock = datetime.combine(week - timedelta(days=7), time(0, 0)).isoformat()
        answers = seed["confirmations"]
        assert {a["state"] for a in answers} == {"confirmed", "declined"}
        assert all(a["created_at"] < clock for a in answers), week
        lines = [r for r in seed["audit_log"] if r["table_name"] == "confirmations"
                 or (r["table_name"] == "assignments" and r["action"] == "published")]
        assert len(lines) == len(answers) + sum(a["status"] == "published" for a in seed["assignments"])
        assert all(r["at"] < clock for r in lines), [(r["at"], r["summary"]) for r in lines if r["at"] >= clock]
        assert sample_store.said_on(week) == week - timedelta(days=8)
        # The store numbers the seed's rows from 1 in order: an assignment's line names the one it is about.
        for r in (r for r in seed["audit_log"] if r["table_name"] == "assignments"):
            a = seed["assignments"][r["record_id"] - 1]
            assert (a["status"] == "published") == (r["action"] == "published"), r["summary"]
    db = Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)
    published = db.rows("audit_log", table_name="assignments", action="published")
    rows = db.rows("assignments")
    assert set(published["record_id"].astype(int)) == set(rows.loc[rows["status"] == "published", "id"].astype(int))


def test_exception_approvals_follow_the_catalog_and_levels_are_program_manager_rights():
    # The rules catalog names a role to approve each rule's exceptions, so each role it names may write an
    # approval (rulesettings.may_approve keeps it to that role's own rules). Levels stay with program
    # managers; Group reservations is named for no rule, so it approves nothing.
    assert store.can(PM, "overrides") and store.can(PM, "levels")
    for role in (LEAD, "Volunteer team", "Lodge & operations"):
        assert store.can(role, "overrides") and not store.can(role, "levels"), role
    for role in (STAFF, "Group reservations", C.DISPLAY_ROLE):
        assert not store.can(role, "overrides") and not store.can(role, "levels"), role
    assert store.TABLES["overrides"][0] == "Roundup_Exception_Approval__c"
    assert store.TABLES["staff_levels"][0] == "Roundup_Staff_Level__c"


def test_an_approval_and_a_level_round_trip(tmp_path):
    db = Store.open("real", tmp_path)
    rid = db.add("overrides", PM, "Approved an exception", violation_key="k1", rule_id="staff_double_booked",
                 details="x", approved_by_role=PM, status="active")
    db.update("overrides", rid, PM, "Withdrew it", action="withdrawn", status="withdrawn")
    assert db.get("overrides", rid)["status"] == "withdrawn"
    db.add("staff_levels", PM, "Level set", staff_id="ann", department="Equestrian", level="Level 2",
           set_by_role=PM)
    assert list(db.rows("staff_levels")["level"]) == ["Level 2"]
    with pytest.raises(NotAllowed):
        db.add("overrides", STAFF, "No", violation_key="k2", rule_id="x", approved_by_role=STAFF, status="active")


def test_an_older_store_gets_new_columns(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / store.DB_FILE)
    old.execute("CREATE TABLE overrides (id INTEGER PRIMARY KEY, violation_key TEXT NOT NULL, rule_id TEXT NOT NULL, "
                "summary TEXT, approved_by_role TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', created_at TEXT)")
    old.commit()
    old.close()
    db = Store.open("real", tmp_path)
    assert "details" in store.columns("overrides")
    db.add("overrides", PM, "Approved", violation_key="k", rule_id="x", details="y", approved_by_role=PM,
           status="active")
    assert db.rows("overrides").iloc[0]["details"] == "y"


def test_the_fingerprint_covers_every_table_the_schedule_reads(tmp_path):
    db = Store.open("real", tmp_path)
    for table in planning.FRAMES:
        before = db.fingerprint()
        cols = {c for c in store.columns(table) if c not in ("id", "created_at")}
        row = {c: "x" for c in cols}
        row.update({k: 1 for k in ("weekday", "daily_limit", "weekly_limit") if k in cols})
        db.add(table, PM, f"a {table} row", check=False, **row)
        assert db.fingerprint() != before, table


def test_reading_holds_writes_off():
    """Store.reading: several reads as one picture (ui.load_planned's plans and their fingerprint). A write
    waits until the block ends, then lands."""
    db = fresh()
    wrote = []
    writer = threading.Thread(target=lambda: wrote.append(db.add(
        "assignments", PM, "Draft: Pat on a lesson", event_id="e1", kind="staff", value="pat", status="draft",
        created_by_role=PM)))
    with db.reading():
        before = db.fingerprint()
        writer.start()
        writer.join(0.2)
        assert writer.is_alive() and not wrote and db.fingerprint() == before  # held off
    writer.join(5)
    assert not writer.is_alive() and len(wrote) == 1 and db.fingerprint() != before


def test_reading_holds_another_workers_writes_off_too(tmp_path):
    """A second worker on the same file (another process, as a host may run several) has a connection and a lock of
    its own, so this store's lock doesn't stop it. The block is one read transaction: its write waits for the
    block's end too, and what the block reads stays one picture."""
    here, there = Store.open("real", tmp_path), Store.open("real", tmp_path)
    wrote = []
    writer = threading.Thread(target=lambda: wrote.append(there.add(
        "assignments", PM, "Put on a lesson", event_id="e1", kind="staff", value="pat", status="published",
        created_by_role=PM)))
    with here.reading():
        before = here.fingerprint()
        writer.start()
        writer.join(0.3)
        assert writer.is_alive() and not wrote and here.fingerprint() == before  # held off
        assert len(here.rows("assignments")) == 0
    writer.join(10)
    assert not writer.is_alive() and len(wrote) == 1
    assert here.fingerprint() != before and len(here.rows("assignments")) == 1
    # Inside a write's own transaction (this thread's), the block reads in it and leaves it open.
    here.conn.execute("UPDATE meta SET value = value WHERE key = 'version'")
    assert here.conn.in_transaction
    with here.reading():
        here.fingerprint()
    assert here.conn.in_transaction
    here.conn.commit()


def test_a_write_during_a_load_is_never_pinned(monkeypatch):
    """ui.load_planned read the plans before their fingerprint: a write landing between the two kept the schedule
    from before it under the new fingerprint, so every page and the TV board showed it until the next write. Here
    someone publishes just as the plans are read; the next load shows it."""
    from roundup import ui
    ui._with_plans.clear()
    db = Store.open("sample")  # the invented seed: it has plans, so the load goes through the cache
    snap = ui.load("sample")[0]
    lesson = snap.events[(snap.events["status"] != "cancelled")
                         & snap.events["event_type"].isin(C.PROGRAM_EVENT_TYPES)].iloc[0]
    staff = snap.staff[snap.staff["role"] != "volunteer"]
    who = next(s for s in staff["staff_id"] if s not in list(lesson["staff"]))
    read = planning.Plans.from_store
    writer: list[threading.Thread] = []

    def from_store(cls, db_):
        plans = read(db_)
        if not writer:  # the first read: a manager publishes while the load is under way
            writer.append(threading.Thread(target=lambda: db.add(
                "assignments", PM, "Put on a lesson", event_id=lesson["event_id"], kind="staff", value=who,
                status="published", created_by_role=PM)))
            writer[0].start()
            writer[0].join(0.3)
        return plans

    monkeypatch.setattr(planning.Plans, "from_store", classmethod(from_store))
    ui.load_planned("sample", C.DISPLAY_ROLE, db)
    writer[0].join(5)
    assert not writer[0].is_alive()
    events = ui.load_planned("sample", C.DISPLAY_ROLE, db)[0].events
    assert who in list(events.loc[events["event_id"] == lesson["event_id"], "staff"].iloc[0])
    ui._with_plans.clear()


def test_a_batch_is_this_threads_own_and_every_audit_line_has_one():
    db = fresh()
    seen: dict[str, str] = {}

    def click(name: str) -> None:
        with db.batch() as bid:
            seen[name] = bid
            db.add("duties", PM, f"Added {name}", title=name, kind="opening", day="2026-12-09", start_time="07:30",
                   end_time="08:00")
    with db.batch() as outer:
        worker = threading.Thread(target=click, args=("other",))
        worker.start()
        worker.join()
        db.add("duties", PM, "Added mine", title="mine", kind="opening", day="2026-12-09", start_time="07:30",
               end_time="08:00")
    log = db.rows("audit_log")
    assert seen["other"] != outer
    assert dict(zip(log["summary"], log["batch"])) == {"Added other": seen["other"], "Added mine": outer}
    db.add("duties", PM, "Added alone", title="alone", kind="opening", day="2026-12-09", start_time="07:30",
           end_time="08:00")
    assert db.rows("audit_log").iloc[-1]["batch"] not in (outer, seen["other"])
