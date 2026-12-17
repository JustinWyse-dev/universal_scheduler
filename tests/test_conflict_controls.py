"""The Conflicts page as the place conflicts are decided: rules changed on the page, reviews (I'm on it,
Not a problem), swaps and moves, ready-made fixes, and who may do what (narrow: the role that runs what a
rule is about). Invented data only; the page tests run in sample mode with data/raw/ pointed at an empty
folder."""
from __future__ import annotations

import html
import re
from datetime import date

import pandas as pd
import pytest

from roundup import catalog, fixes, planning, rules, rulesettings, store
from roundup import config as C
from roundup.store import NotAllowed, Store
from tests.conftest import MON, SAT, ev, events, person, resources_df, staff_df
from tests.test_pages import errors, run_page

PM, LEAD, STAFF = "Program manager", "Leadership", "Staff member"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def _week_of_shifts(staff_id, days, hours_per_day, start_day=MON):
    first = pd.Timestamp(start_day)
    rows = []
    for i in range(days):
        d = (first + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        end = pd.Timestamp(f"{d} 08:00") + pd.Timedelta(hours=hours_per_day)
        rows.append(ev("Shift", start=f"{d} 08:00", end=str(end), event_type="staff shift", code="", staff=[staff_id]))
    return rows


def _two_at_once():
    """Sam on two programs at once; Pat and Lee free."""
    a = ev("AR - Sample Club", staff=["sam"], event_id="a")
    b = ev("FTB - Demo Group", staff=["sam"], event_id="b")
    return events(a, b), staff_df(person("sam"), person("pat"), person("lee")), resources_df(("V1", "Van 1", "vehicle"))


def _hit(found: pd.DataFrame, rule_id: str) -> dict:
    return found[found["rule_id"] == rule_id].iloc[0].to_dict()


# ---------------------------------------------------------------------------
# Rules as changed on the page
# ---------------------------------------------------------------------------
def test_a_change_applies_inside_using_and_nac_defaults_come_back_after():
    default = catalog.setting("weekly_hours", "hourly_max")
    assert default == catalog.default_setting("weekly_hours", "hourly_max") and catalog.overrides() == {}
    with catalog.using({"weekly_hours": {"enabled": True, "severity": "", "settings": {"hourly_max": 30}}}):
        assert catalog.setting("weekly_hours", "hourly_max") == 30 and rules.hourly_max() == 30
        assert catalog.state("weekly_hours")["changed"]
        with catalog.using({}):
            assert catalog.setting("weekly_hours", "hourly_max") == default
        assert catalog.setting("weekly_hours", "hourly_max") == 30
    assert catalog.setting("weekly_hours", "hourly_max") == default and catalog.overrides() == {}
    assert not catalog.state("weekly_hours")["changed"]


def test_a_rule_turned_off_loses_its_hits_everywhere_the_rules_run():
    df, staff, res = _two_at_once()
    assert "staff_double_booked" in set(rules.run_all_checks(df, staff, res)["rule_id"])
    db = fresh()
    rulesettings.save(db, PM, "staff_double_booked", enabled=False, note="Testing the switch")
    plans = planning.Plans.from_store(db)
    assert not plans.empty  # a rule change alone is a plan the schedule reads
    assert "staff_double_booked" not in set(rules.run_all_checks(df, staff, res, plans=plans)["rule_id"])
    rulesettings.reset(db, PM, "staff_double_booked")
    plans = planning.Plans.from_store(db)
    assert "staff_double_booked" in set(rules.run_all_checks(df, staff, res, plans=plans)["rule_id"])


def test_a_conflict_rule_can_count_as_a_check():
    df, staff, res = _two_at_once()
    db = fresh()
    rulesettings.save(db, PM, "staff_double_booked", severity="check")
    found = rules.run_all_checks(df, staff, res, plans=planning.Plans.from_store(db))
    assert _hit(found, "staff_double_booked")["severity"] == "check"


def test_lowering_the_weekly_hours_adds_hits():
    df = events(*_week_of_shifts("gf", 5, 8))  # 40 hours: inside NAC's 41
    staff = staff_df(person("gf", role="group facilitator"))
    assert rules.check_weekly_hours(df, staff) == []
    db = fresh()
    rulesettings.save(db, LEAD, "weekly_hours", settings={"hourly_max": 38})
    with catalog.using(rulesettings.overrides(planning.Plans.from_store(db))):
        hits = rules.check_weekly_hours(df, staff)
    assert len(hits) == 1 and "limit 38 h" in hits[0].message


def test_a_saved_rule_is_bounded_kept_in_the_log_and_can_go_back_to_the_default():
    db = fresh()
    rulesettings.save(db, LEAD, "weekly_hours", settings={"hourly_max": 38}, note="Agreed at the meeting")
    got = rulesettings.overrides(planning.Plans.from_store(db))["weekly_hours"]
    assert got["settings"] == {"hourly_max": 38} and got["role"] == LEAD and got["note"] == "Agreed at the meeting"
    rulesettings.save(db, LEAD, "weekly_hours", settings={"hourly_max": 500})  # past the input's bounds
    assert rulesettings.overrides(planning.Plans.from_store(db))["weekly_hours"]["settings"] == {"hourly_max": 60}
    assert list(db.rows("rule_settings")["status"]) == ["replaced", "active"]
    # The same numbers as the catalog: back to NAC's default.
    rulesettings.save(db, LEAD, "weekly_hours", settings={"hourly_max": catalog.default_setting("weekly_hours",
                                                                                                "hourly_max")})
    assert rulesettings.overrides(planning.Plans.from_store(db)) == {}
    assert set(db.rows("audit_log")["table_name"]) == {"rule_settings"}


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------
def test_not_a_problem_clears_a_hit_and_in_hand_keeps_it_counting():
    found = rules.violations_frame([
        rules.Violation("staff_double_booked", "Staff member double-booked", date(2026, 12, 9), ("e1", "e2"), "Sam",
                        "Sam is on two things at once.", "Move one."),
        rules.Violation("vehicle_double_booked", "Vehicle double-booked", date(2026, 12, 9), ("e3", "e4"), "Van 1",
                        "Van 1 is booked twice.", "Move one."),
    ])
    k1, k2 = list(found["key"])
    reviews = pd.DataFrame([
        {"id": 1, "violation_key": k1, "rule_id": "staff_double_booked", "state": "not_a_problem",
         "reason": "Fine as booked", "note": "Checked with the team", "reviewed_by_role": PM, "status": "active",
         "created_at": "2026-12-16T09:00:00"},
        {"id": 2, "violation_key": k2, "rule_id": "vehicle_double_booked", "state": "in_hand", "reason": "",
         "note": "", "reviewed_by_role": "Lodge & operations", "status": "active", "created_at": "2026-12-16T09:05:00"},
    ])
    out = rules.apply_reviews(found, reviews).set_index("key")
    assert out.loc[k1, "severity"] == "cleared" and "cleared" in rules.QUIET
    assert out.loc[k1, "review_note"] == "Fine as booked · Checked with the team"
    assert out.loc[k2, "severity"] == "conflict" and out.loc[k2, "review_state"] == "in_hand"
    assert out.loc[k2, "reviewed_by"] == "Lodge & operations"
    reviews.loc[0, "status"] = "reopened"
    assert rules.apply_reviews(found, reviews).set_index("key").loc[k1, "severity"] == "conflict"


def test_a_review_in_the_store_reaches_the_rules():
    df, staff, res = _two_at_once()
    db = fresh()
    key = _hit(rules.run_all_checks(df, staff, res), "staff_double_booked")["key"]
    db.add("reviews", PM, "Not a problem", violation_key=key, rule_id="staff_double_booked", state="not_a_problem",
           reason="Same booking entered twice", note="", reviewed_by_role=PM, status="active")
    found = rules.run_all_checks(df, staff, res, plans=planning.Plans.from_store(db))
    assert found.set_index("key").loc[key, "severity"] == "cleared"


# ---------------------------------------------------------------------------
# Swaps and moves
# ---------------------------------------------------------------------------
def test_a_swap_takes_the_persons_place_and_ends_the_double_booking():
    df, staff, res = _two_at_once()
    plans = planning.Plans(assignments=pd.DataFrame([{"id": 1, "event_id": "b", "kind": "staff", "value": "pat",
                                                      "replaces": "sam", "status": "draft"}]))
    merged = planning.merge(df, plans, staff)
    swapped = merged.set_index("event_id").loc["b"]
    assert swapped["staff"] == ["pat"] and planning.drafts_on(swapped) == [("staff", "pat instead of sam")]
    assert "staff_double_booked" not in set(rules.run_all_checks(merged, staff, res)["rule_id"])
    # Without `replaces` it's an addition: Sam stays on, and still double-booked.
    added = planning.Plans(assignments=pd.DataFrame([{"id": 1, "event_id": "b", "kind": "staff", "value": "pat",
                                                      "replaces": "", "status": "draft"}]))
    assert planning.merge(df, added, staff).set_index("event_id").loc["b"]["staff"] == ["sam", "pat"]


def test_a_move_gives_the_booking_its_new_time():
    df, staff, res = _two_at_once()
    old = df.set_index("event_id").loc["b"]
    plans = planning.Plans(assignments=pd.DataFrame([{
        "id": 1, "event_id": "b", "kind": planning.MOVE, "status": "draft",
        "value": planning.span_text("2026-12-09 15:00", "2026-12-09 16:15"),
        "replaces": planning.span_text(old["start"], old["end"])}]))
    merged = planning.merge(df, plans, staff).set_index("event_id")
    assert merged.loc["b", "start"] == pd.Timestamp("2026-12-09 15:00")
    assert "staff_double_booked" not in set(rules.run_all_checks(merged.reset_index(), staff, res)["rule_id"])


def test_a_move_never_overwrites_a_booking_whose_time_changed_in_its_source():
    df, staff, _ = _two_at_once()
    old = df.set_index("event_id").loc["b"]
    move = {"id": 1, "event_id": "b", "kind": planning.MOVE, "status": "published",
            "value": planning.span_text("2026-12-09 15:00", "2026-12-09 16:15"),
            "replaces": planning.span_text(old["start"], old["end"])}
    plans = planning.Plans(assignments=pd.DataFrame([move]))
    assert planning.stale_moves(df, plans) == []
    # Someone moves the booking in Outlook after the move was planned: Outlook's time stands.
    changed = df.copy()
    i = changed.index[changed["event_id"] == "b"][0]
    changed.at[i, "start"], changed.at[i, "end"] = pd.Timestamp("2026-12-09 11:00"), pd.Timestamp("2026-12-09 12:15")
    merged = planning.merge(changed, plans, staff).set_index("event_id")
    assert merged.loc["b", "start"] == pd.Timestamp("2026-12-09 11:00")
    [stale] = planning.stale_moves(changed, plans)
    assert stale["id"] == 1 and stale["now"][0] == pd.Timestamp("2026-12-09 11:00")
    assert stale["was"][0] == pd.Timestamp(old["start"]) and stale["to"][0] == pd.Timestamp("2026-12-09 15:00")
    from roundup.views.assign import stale_move_text
    words = stale_move_text(stale)
    assert "its time changed in Outlook after the move was planned" in words and "that time stands" in words
    # A second move planned from the first one's time still applies on top of it.
    second = {"id": 2, "event_id": "b", "kind": planning.MOVE, "status": "draft",
              "value": planning.span_text("2026-12-09 17:00", "2026-12-09 18:15"),
              "replaces": planning.span_text("2026-12-09 15:00", "2026-12-09 16:15")}
    both = planning.Plans(assignments=pd.DataFrame([move, second]))
    assert planning.merge(df, both, staff).set_index("event_id").loc["b", "start"] == pd.Timestamp("2026-12-09 17:00")
    assert planning.stale_moves(df, both) == []
    # With the source changed, both are left out (each was planned from a time the booking no longer has).
    assert [m["id"] for m in planning.stale_moves(changed, both)] == [1, 2]
    assert planning.merge(changed, both, staff).set_index("event_id").loc["b", "start"] == pd.Timestamp("2026-12-09 11:00")


def test_a_move_the_source_has_caught_up_with_is_done_not_left_out():
    df, staff, _ = _two_at_once()
    old = df.set_index("event_id").loc["b"]
    move = {"id": 1, "event_id": "b", "kind": planning.MOVE, "status": "published",
            "value": planning.span_text("2026-12-09 15:00", "2026-12-09 16:15"),
            "replaces": planning.span_text(old["start"], old["end"])}
    plans = planning.Plans(assignments=pd.DataFrame([move]))
    # The planner did as Roundup asked and moved it in Outlook too: no "Roundup didn't move it" alarm.
    synced = df.copy()
    i = synced.index[synced["event_id"] == "b"][0]
    synced.at[i, "start"], synced.at[i, "end"] = pd.Timestamp("2026-12-09 15:00"), pd.Timestamp("2026-12-09 16:15")
    assert planning.stale_moves(synced, plans) == []
    assert planning.merge(synced, plans, staff).set_index("event_id").loc["b", "start"] == pd.Timestamp("2026-12-09 15:00")


def test_a_move_draft_carries_every_conflict_on_its_booking():
    df, staff, res = _two_at_once()  # a and b both have Sam at the same time
    found = rules.run_all_checks(df, staff, res)
    move = planning.span_text("2026-12-09 12:45", "2026-12-09 14:00")
    # A swap draft owns only the hits about what it adds; a move owns every hit at the booking's new time.
    assert planning.caused_by(found, "b", "staff", "lee").empty
    assert "staff_double_booked" in set(planning.caused_by(found, "b", planning.MOVE, move)["rule_id"])


def test_check_cards_say_check_or_confirm_never_move_a_lesson_that_should_stay():
    staff = staff_df(person("sam", name="Sam Example"))
    res = resources_df()
    # Back to back, sharing only setup and takedown time: confirm the hand-off.
    a = ev("AR - Sample Club", staff=["sam"], event_id="a", buffer_after_min=15)
    b = ev("FTB - Demo Group", start="2026-12-09 14:00", end="2026-12-09 15:00", staff=["sam"], event_id="b",
           buffer_before_min=15)
    df = events(a, b)
    hit = _hit(rules.run_all_checks(df, staff, res), "staff_double_booked")
    assert hit["severity"] == "check"
    assert rules.headline(hit, df).startswith("Confirm Sam Example's hand-off")
    # A meeting during time off: check whether they're needed, never "find cover".
    off = ev("Time off", event_type="time off", code="", staff=["sam"], event_id="t")
    meeting = ev("Staff meeting", event_type="meeting", code="", staff=["sam"], event_id="m")
    df = events(off, meeting)
    hit = _hit(rules.run_all_checks(df, staff, res), "staff_double_booked")
    assert hit["severity"] == "check"
    assert rules.headline(hit, df) == "Check whether Sam Example is needed at “Staff meeting”"
    # Two lessons at once is still a conflict, and still says to move one.
    df, staff2, res2 = _two_at_once()
    hit = _hit(rules.run_all_checks(df, staff2, res2), "staff_double_booked")
    assert hit["severity"] == "conflict" and rules.headline(hit, df).startswith("Move one of")


def test_the_conflicts_badge_counts_what_the_bottom_line_counts(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    [line] = [m.value for m in at.markdown if "rb-bluf-line" in m.value]
    found = re.search(r"(\d+) conflicts? needs? a decision", line)
    n = int(found.group(1)) if found else 0
    labels = [p.proto.label for p in at.get("page_link")]
    [badge] = [x for x in labels if x.startswith("Conflicts")]
    assert badge == (f"Conflicts ({n})" if n else "Conflicts"), (badge, line)


def test_headlines_keep_abbreviations_and_count_days_off():
    assert rules._first_sentence("Ask the St. George team. Then call.") == "Ask the St. George team"
    assert rules._first_sentence("Swap with Mt. Timpanogos staff") == "Swap with Mt. Timpanogos staff"
    v = {"rule_id": "days_off", "subject": "Sam Example", "date": date(2026, 12, 9), "event_ids": (),
         "message": "Sam Example (instructor) works 7 days in the week of Dec 7: no days off."}
    assert rules.headline(v) == f"Give Sam Example {rules.min_days_off()} days off in the week of Dec 7"
    v["message"] = "Sam Example (instructor) works 6 days in the week of Dec 7: only 1 day off."
    assert rules.headline(v) == "Give Sam Example a second day off in the week of Dec 7"


# ---------------------------------------------------------------------------
# Ready-made fixes ("Ways to fix it")
# ---------------------------------------------------------------------------
def test_a_double_booked_person_gets_swap_options_that_settle_it():
    df, staff, res = _two_at_once()
    plans = planning.Plans()
    v = _hit(rules.run_all_checks(df, staff, res, plans=plans), "staff_double_booked")
    found, words = fixes.options(v, df, staff, res, plans)
    assert found and words
    best = found[0]
    assert best.label.startswith("Swap in ") and best.solves and best.breaks == ()
    row = best.rows[0]
    assert row["kind"] == "staff" and row["replaces"] == "sam" and row["value"] in ("pat", "lee")
    assert "takes Sam's place" in best.changes
    # Added as a draft, the double-booking is gone.
    plans = planning.Plans(assignments=pd.DataFrame([{"id": 1, "status": "draft", **row}]))
    after = rules.run_all_checks(planning.merge(df, plans, staff), staff, res, plans=plans)
    assert v["key"] not in set(after["key"])


def test_a_double_booked_vehicle_gets_moved_to_a_free_one():
    a = ev("V1- Sample pickup", start=f"{SAT} 09:00", end=f"{SAT} 11:00", event_type="vehicle", code="",
           vehicles=["V1"], event_id="t1")
    b = ev("V1- Demo field trip", start=f"{SAT} 10:00", end=f"{SAT} 12:00", event_type="vehicle", code="",
           vehicles=["V1"], event_id="t2")
    c = ev("V2- Busy elsewhere", start=f"{SAT} 08:00", end=f"{SAT} 13:00", event_type="vehicle", code="",
           vehicles=["V2"], event_id="t3")
    df, staff = events(a, b, c), staff_df(person("sam"))
    res = resources_df(("V1", "Van 1", "vehicle"), ("V2", "Van 2", "vehicle"), ("V3", "Van 3", "vehicle"),
                       ("B5", "Bus 5", "vehicle"))
    plans = planning.Plans()
    v = _hit(rules.run_all_checks(df, staff, res, plans=plans), "vehicle_double_booked")
    found, _ = fixes.options(v, df, staff, res, plans)
    labels = [f.label for f in found]
    assert labels and labels[0].startswith("Move to Van 3")  # a van first; Van 2 is out on another trip
    assert not any("Van 2" in x for x in labels)
    row = found[0].rows[0]
    assert row == {"event_id": row["event_id"], "kind": "vehicle", "value": "V3", "replaces": "V1"}
    assert found[0].solves and found[0].breaks == ()
    assert any("Check it seats the group" in f.changes for f in found if "Bus 5" in f.label)
    plans = planning.Plans(assignments=pd.DataFrame([{"id": 1, "status": "draft", **row}]))
    after = rules.run_all_checks(planning.merge(df, plans, staff), staff, res, plans=plans)
    assert "vehicle_double_booked" not in set(after["rule_id"])


def test_no_one_free_says_so_in_words():
    df, _, res = _two_at_once()
    staff = staff_df(person("sam"))  # nobody else to ask
    v = _hit(rules.run_all_checks(df, staff, res, plans=planning.Plans()), "staff_double_booked")
    found, words = fixes.options(v, df, staff, res, planning.Plans())
    assert found == [] and "approve it as an exception" in words


# ---------------------------------------------------------------------------
# Who may do what
# ---------------------------------------------------------------------------
GR, LODGE = "Group reservations", "Lodge & operations"


def test_rules_are_changed_only_by_the_role_that_runs_them():
    for role in (LEAD, PM, "Volunteer team", LODGE, GR):
        assert store.can(role, "review"), role
    for role in (STAFF, "Volunteer", C.DISPLAY_ROLE):
        assert not store.can(role, "review") and not store.can(role, "rules") and not store.can(role, "overrides")
    assert not store.can(GR, "rules") and not store.can(GR, "overrides")  # it runs no rule of its own
    # Each role changes only the rules the catalog names it to approve.
    assert rulesettings.may_change(LEAD, "weekly_hours") and not rulesettings.may_change(LEAD, "vehicle_double_booked")
    assert rulesettings.may_change(LODGE, "vehicle_double_booked") and rulesettings.may_change(LODGE, "room_double_booked")
    assert not rulesettings.may_change(LODGE, "staff_double_booked")
    assert not rulesettings.may_change(PM, "weekly_hours")
    assert rulesettings.may_change("Volunteer team", "volunteer_unfilled")
    assert not rulesettings.may_change(GR, "volunteer_unfilled")
    assert not rulesettings.may_change(LEAD, "export_stale")  # Prepare files enforces it
    # A program manager: only rules whose programs are all its own (a rule for every program needs every one).
    assert rulesettings.may_change(PM, "horse_work_limit", ["Equestrian"])
    assert not rulesettings.may_change(PM, "horse_work_limit", ["Recreation"])
    assert not rulesettings.may_change(PM, "staff_double_booked", ["Recreation"])
    assert rulesettings.may_change(PM, "staff_double_booked")  # My programs: every program
    db = fresh()
    with pytest.raises(NotAllowed):
        rulesettings.save(db, PM, "weekly_hours", settings={"hourly_max": 38})
    with pytest.raises(NotAllowed):
        rulesettings.save(db, PM, "horse_work_limit", settings={"daily": 2}, mine=["Recreation"])
    with pytest.raises(NotAllowed):
        db.add("reviews", STAFF, "No", violation_key="k", rule_id="x", state="in_hand", reviewed_by_role=STAFF)
    assert db.rows("rule_settings").empty and db.rows("reviews").empty


def _conflict(rule_id: str, severity: str = "conflict") -> dict:
    return {"key": f"k-{rule_id}", "rule_id": rule_id, "rule": catalog.rule(rule_id).name, "severity": severity,
            "date": date(2026, 12, 9), "message": "Invented for a test."}


def test_only_the_approver_or_leadership_says_a_conflict_is_not_a_problem():
    everything = tuple(store.REVIEW_REASONS)
    # Group reservations never clears a person double-booked, whatever the reason, even one counted as a check.
    assert rulesettings.clear_reasons(GR, "staff_double_booked", "conflict") == ()
    assert rulesettings.clear_reasons(GR, "staff_double_booked", "check") == ()
    assert not rulesettings.may_take_on(GR, "staff_double_booked", "check")
    db = fresh()
    for reason in everything:
        with pytest.raises(NotAllowed):
            rulesettings.review(db, GR, _conflict("staff_double_booked"), "not_a_problem", reason)
    with pytest.raises(NotAllowed):
        rulesettings.review(db, GR, _conflict("staff_double_booked"), "in_hand")
    assert db.rows("reviews").empty
    # The rule's approver (a program manager on its own programs) and Leadership may.
    assert rulesettings.clear_reasons(PM, "staff_double_booked", "conflict", ["Recreation"], ["Recreation"]) == everything
    assert rulesettings.clear_reasons(PM, "staff_double_booked", "conflict", ["Equestrian"], ["Recreation"]) == ()
    assert rulesettings.clear_reasons(LEAD, "staff_double_booked", "conflict") == everything
    rulesettings.review(db, LEAD, _conflict("staff_double_booked"), "not_a_problem", "Fine as booked")
    assert list(db.rows("reviews")["reviewed_by_role"]) == [LEAD]
    # Nobody clears another team's hit, not as a check and not as a data slip: a cleared hit stops
    # counting everywhere, the HandsOn Connect file's conflict stop included.
    assert rulesettings.clear_reasons(GR, "outside_availability", "check") == ()
    assert rulesettings.clear_reasons(GR, "vehicle_double_booked", "conflict") == ()
    assert rulesettings.clear_reasons(GR, "lodge_turnover", "check") == ()
    assert rulesettings.clear_reasons(PM, "room_double_booked", "conflict") == ()
    assert rulesettings.clear_reasons(LODGE, "horse_double_booked", "conflict") == ()
    assert rulesettings.clear_reasons(LODGE, "vehicle_double_booked", "conflict") == everything
    assert rulesettings.clear_reasons(LODGE, "on_time_off", "conflict") == ()
    for reason in everything:
        with pytest.raises(NotAllowed):
            rulesettings.review(db, GR, _conflict("vehicle_double_booked"), "not_a_problem", reason)
    # I'm on it: the role that answers for the rule, on its own programs; anyone who reviews, for a check
    # that isn't about people's time (hours outside someone's usual week and two departments are).
    assert rulesettings.may_take_on(LODGE, "room_double_booked", "conflict")
    assert not rulesettings.may_take_on(LODGE, "staff_double_booked", "conflict")
    assert not rulesettings.may_take_on(LEAD, "staff_double_booked", "conflict")
    assert rulesettings.may_take_on(LEAD, "days_off", "conflict")
    assert rulesettings.may_take_on(GR, "lodge_turnover", "check")
    assert not rulesettings.may_take_on(GR, "outside_availability", "check")
    assert not rulesettings.may_take_on(GR, "two_departments", "check")
    assert not rulesettings.may_take_on(STAFF, "outside_availability", "check")
    # Approving an exception: only the named approver, on what it answers for.
    assert rulesettings.may_approve(PM, "staff_double_booked", ["Recreation"], ["Recreation"])
    assert not rulesettings.may_approve(PM, "staff_double_booked", ["Equestrian"], ["Recreation"])
    assert not rulesettings.may_approve(LEAD, "staff_double_booked") and rulesettings.may_approve(LEAD, "weekly_hours")
    assert rulesettings.may_approve(LODGE, "vehicle_double_booked")
    assert not rulesettings.may_approve(LODGE, "horse_double_booked") and not rulesettings.may_approve(GR, "room_double_booked")
    with pytest.raises(NotAllowed):
        rulesettings.approve(db, LEAD, _conflict("staff_double_booked"))
    assert db.rows("overrides").empty


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _cards(at) -> list[tuple[str, str]]:
    """(anchor, the card's heading and the lines under it) for every card drawn: the anchor is a marker of
    its own just before the heading (Streamlit gives each heading an id made from its words)."""
    md = [m.value for m in at.markdown]
    return [(h, "".join(md[i + 1:i + 3]))
            for i, text in enumerate(md) for h in re.findall(r"id='rb-c-([0-9a-f]+)'", text)]


def _to_review(at) -> int:
    tiles = next(m.value for m in at.markdown if "rb-kpis" in m.value)
    return int(re.search(r"rb-kpi-n'>(\d+)</span><span class='rb-kpi-label'>[^<]*To review", tiles).group(1))


@pytest.mark.parametrize("role", [LEAD, PM])
def test_the_page_leads_with_the_bottom_line(monkeypatch, role):
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    md = [m.value for m in at.markdown]
    [line] = [x for x in md if "rb-bluf-line" in x]
    assert re.search(r"\d+ conflicts? needs? a decision from \w{3} \d+ to \w{3} \d+\.", line) and "Start with" in line
    # "Fix first" is a real h2 (ui.section), then the list, each with who decides.
    assert md.index(line) < md.index("<h2 class='rb-h2'>Fix first</h2>")
    [fix_first] = [x for x in md if "rb-bluf-list" in x]
    assert "Decided by: " in fix_first and "href='#rb-c-" in fix_first
    assert not any("<h2" in x or "<h3" in x for x in md if "rb-bluf-list" in x or "rb-cc-meta" in x)
    # Every card leads with its heading (ui.subsection, the anchor Fix first links to), then by when and who.
    cards = _cards(at)
    assert cards and all("rb-cc-title" in body and "Decide " in body for _, body in cards)
    tabs = [t.label for t in at.tabs]
    assert tabs[0] == "Conflicts & checks" and tabs[1].startswith("Rules")
    # The Rules tab lists every rule in the catalog's groups, the standing exceptions, and (on the shared
    # demo) that a change there reaches everyone.
    labels = [e.label for e in at.expander]
    for ids in rulesettings.GROUPS.values():
        for rid in ids:
            assert any(x.startswith(catalog.rule(rid).name) for x in labels), rid
    assert "<h2 class='rb-h2'>Standing exceptions</h2>" in md
    standing = next(x for x in md if "rb-standing" in x)
    assert all(html.escape(a.description) in standing for a in catalog.allowed())
    if C.DEMO_STORE == "shared":
        assert any("Changes here apply to everyone using this demo until someone chooses Start the demo over."
                   in x for x in md)


def test_a_program_manager_changes_a_rule_they_approve(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "equestrian"})
    at.session_state["rs-x-horse_work_limit"] = True
    at.run()
    assert errors(at) == []
    at.number_input(key="rs-horse_work_limit-daily").set_value(2)
    at.text_input(key="rs-horse_work_limit-note").set_value("Trying a lighter day")
    at.button(key="rs-horse_work_limit-save").click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    saved = db.rows("rule_settings")
    assert len(saved) == 1 and saved.iloc[0]["rule_id"] == "horse_work_limit"
    assert saved.iloc[0]["changed_by_role"] == PM and '"daily": 2' in saved.iloc[0]["settings"]
    log = db.rows("audit_log").iloc[-1]
    assert log["table_name"] == "rule_settings" and log["role"] == PM
    assert any(t.label == "Rules (1 changed)" for t in at.tabs)
    # A rule whose exceptions Leadership approves stays read-only for a program manager, and so does a rule
    # for every program while My programs is only Equestrian.
    for rid in ("weekly_hours", "staff_double_booked", "arena_horse_limit"):
        at.session_state[f"rs-x-{rid}"] = True
    at.run()
    assert not [b for b in at.button if b.key in ("rs-weekly_hours-save", "rs-staff_double_booked-save")]
    assert at.number_input(key="rs-weekly_hours-hourly_max").disabled
    assert at.toggle(key="rs-staff_double_booked-on").disabled
    assert not at.number_input(key="rs-arena_horse_limit-limit").disabled  # Equestrian's own


def test_not_a_problem_moves_an_item_out_of_to_review(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    before = _to_review(at)
    # A staff double-booking in the program manager's own program: it may say so for any reason.
    h = next(x for x, body in _cards(at) if "Staff member double-booked" in body)
    assert at.radio(key=f"nap-why-{h}").options == list(store.REVIEW_REASONS)
    at.radio(key=f"nap-why-{h}").set_value("Fine as booked")
    at.button(key=f"nap-save-{h}").click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    review = db.rows("reviews").iloc[-1]
    assert review["state"] == "not_a_problem" and review["reason"] == "Fine as booked" and review["status"] == "active"
    assert _to_review(at) == before - 1 and h not in [x for x, _ in _cards(at)]
    # Listed under Not a problem, and Reopen brings it back.
    at.segmented_control(key="conf_show").set_value(["Not a problem"]).run()
    assert h in [x for x, _ in _cards(at)]
    at.button(key=f"reopen-{h}").click().run()
    assert errors(at) == [] and _to_review(at) == before


def test_assignments_says_when_a_move_was_left_out(monkeypatch, sample_snapshot):
    at = run_page(monkeypatch, "assign", PM)
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    evs = sample_snapshot.events
    ev = evs[(evs["source"] == "outlook") & ~evs["all_day"]].iloc[0]
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    hour = pd.Timedelta(hours=1)
    # Planned from an hour earlier than the calendar has it now: someone moved it there since.
    db.add("assignments", PM, "A move planned from an older time", event_id=ev["event_id"], kind=planning.MOVE,
           value=planning.span_text(start + 3 * hour, end + 3 * hour),
           replaces=planning.span_text(start - hour, end - hour), status="published", created_by_role=PM)
    at.run()
    assert errors(at) == []
    [note] = [m.value for m in at.markdown if "Roundup didn" in m.value]
    assert "its time changed in Outlook after the move was planned" in note and "that time stands" in note
    [clear] = [b for b in at.button if b.label == "Clear this move"]
    clear.click().run()
    assert errors(at) == []
    assert db.rows("assignments").iloc[-1]["status"] == "dropped"
    assert not [m for m in at.markdown if "Roundup didn" in m.value]


def test_group_reservations_sees_only_the_review_buttons_it_may_use(monkeypatch):
    at = run_page(monkeypatch, "conflicts", GR)
    at.segmented_control(key="conf_show").set_value(["To review", "Checks"]).run()
    assert errors(at) == []
    people = ({rules.rule_name(rid) for rid in rulesettings.PEOPLE_RULES}
              | {catalog.rule(rid).name for rid in rulesettings.PEOPLE_RULES})
    radios = {r.key: r for r in at.radio if r.key and r.key.startswith("nap-why-")}
    takes = {b.key for b in at.button if b.key and b.key.startswith("ioi-save-")}
    cards = _cards(at)
    assert cards
    # Group reservations answers for no rule, so it clears nothing; it may say it's on a check that isn't
    # about people's time.
    assert not radios
    for h, body in cards:
        rule = re.search(r"(?:Conflict|Check|Needs a request) · ([^<]+)</strong>", body).group(1)
        if "Check · " in body and rule not in people:
            assert f"ioi-save-{h}" in takes, rule
        else:
            assert f"ioi-save-{h}" not in takes, rule
    assert not [b for b in at.button if b.label == "Approve as an exception"]
    # Ready-made fixes weigh colleagues' hours: not worked out for a role that doesn't plan.
    assert not [e for e in at.expander if e.label == "Ways to fix it"]


def test_reviews_of_peoples_time_keep_no_note_and_reopen_and_withdraw_check_rights():
    db = fresh()
    rulesettings.review(db, LEAD, _conflict("on_time_off"), "not_a_problem", "Fine as booked",
                        note="Invented reason that must not be kept")
    rulesettings.review(db, LODGE, _conflict("vehicle_double_booked"), "in_hand", note="Swapping vans")
    notes = dict(zip(db.rows("reviews")["rule_id"], db.rows("reviews")["note"]))
    assert notes == {"on_time_off": "", "vehicle_double_booked": "Swapping vans"}
    # Reopen: whoever could have made the review, or the role that did; never another team.
    with pytest.raises(NotAllowed):
        rulesettings.reopen(db, GR, _conflict("on_time_off"), "conflict")
    with pytest.raises(NotAllowed):
        rulesettings.reopen(db, GR, _conflict("vehicle_double_booked"), "conflict")
    assert rulesettings.reopen(db, LODGE, _conflict("vehicle_double_booked"), "conflict") == 1
    assert set(db.rows("reviews")["status"]) == {"active", "reopened"}
    # Withdraw an approval: only the role that may approve it.
    rid = rulesettings.approve(db, LODGE, _conflict("vehicle_double_booked"))
    for role in (GR, PM, LEAD):
        with pytest.raises(NotAllowed):
            rulesettings.withdraw(db, role, rid, _conflict("vehicle_double_booked"))
    rulesettings.withdraw(db, LODGE, rid, _conflict("vehicle_double_booked"))
    assert db.rows("overrides").iloc[-1]["status"] == "withdrawn"


def test_a_ready_made_fix_is_one_click_and_the_conflict_drops_off(monkeypatch):
    # The page starts at today: pin today to the committed sample's own week, where its planted vehicle
    # clash (Sat Dec 12, 2026) is still ahead.
    from datetime import datetime, time

    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)
    at = run_page(monkeypatch, "conflicts", PM)
    h = next(x for x, body in _cards(at) if "Vehicle double-booked" in body)
    at.session_state[f"ways-{h}"] = True
    at.run()
    assert errors(at) == []
    buttons = [b for b in at.button if b.key and b.key.startswith(f"fix-{h}-")]
    assert buttons and buttons[0].label.startswith("Move to ")
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    buttons[0].click().run()
    assert errors(at) == []
    added = db.rows("assignments")
    assert len(added) == before + 1 and added.iloc[-1]["status"] == "draft" and added.iloc[-1]["replaces"]
    assert h not in [x for x, _ in _cards(at)]
    assert any("Saved as a draft" in str(t.value) for t in at.toast)
