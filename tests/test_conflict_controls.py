"""The Conflicts page as the place conflicts are decided: rules changed on the page, reviews (I'm on it,
Fine as booked), swaps and moves, ready-made fixes, and who may do what (narrow: the role that runs what a
rule is about). Invented data only; the page tests run in sample mode with data/raw/ pointed at an empty
folder."""
from __future__ import annotations

import html
import re
from datetime import date

import pandas as pd
import pytest

from roundup import catalog, clash, fixes, planning, rules, rulesettings, store, ui
from roundup import config as C
from roundup.store import NotAllowed, Store
from roundup.views import conflicts
from tests.conftest import MON, SAT, ev, events, person, resources_df, staff_df
from tests.test_conflicts_list import (context, find_row, hits_by_row, line, list_title, open_hit, open_row,
                                       pane_title, pick_kind, rows)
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
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    # The bottom line's first number is what the menu counts over the page's dates (tests/test_conflicts_yours.py).
    found = re.search(r"(\d+) yours to decide", line(at))
    n = int(found.group(1)) if found else 0
    ctx = context(at, PM)
    assert n == ui.decisions_due(ctx, conflicts.DAYS)
    labels = [p.proto.label for p in at.get("page_link")]
    [badge] = [x for x in labels if x.startswith("Conflicts")]
    due = ui.decisions_due(ctx)  # the menu's own days (ui.CONFLICT_DAYS)
    assert badge == (f"Conflicts ({due})" if due else "Conflicts"), (badge, line(at))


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
    # Each label names the trip alone ("Move to Van 3 · Sample pickup"): its van is what the fix changes, and the
    # line under it says which ("“Van 1 · Sample pickup” ... uses Van 3 instead of Van 1").
    assert all(" · Van " not in x and "V1" not in x for x in labels), labels
    assert any(x.endswith(" · Sample pickup") for x in labels) and "“Van 1 · Sample pickup”" in found[0].changes + \
        "".join(f.changes for f in found)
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


def test_a_move_is_never_offered_to_a_block_that_has_started():
    """Three programs in a block that allows two: the moves go to the nearest free blocks. Given `now` (Conflicts
    passes Utah's clock), a block that starts at or before it is no place to move a booking: the next ones are
    offered in its place."""
    df = events(ev("AR - Sample Club", event_id="p0"), ev("IC - Sample Climbers", event_id="p1"),
                ev("FTB - Sample Riders", event_id="p2"))
    staff, res, plans, wed = staff_df(person("sam")), resources_df(), planning.Plans(), date(2026, 12, 9)
    v = _hit(rules.run_all_checks(df, staff, res, plans=plans), "block_capacity")

    def starts(found) -> list[pd.Timestamp]:
        return sorted(planning.span_of(r["value"])[0] for f in found for r in f.rows if r["kind"] == planning.MOVE)
    offered = starts(fixes.options(v, df, staff, res, plans, today=wed)[0])
    assert offered
    now = offered[0].to_pydatetime()  # the soonest block offered has just started
    later = starts(fixes.options(v, df, staff, res, plans, today=wed, now=now)[0])
    assert later and min(later) > pd.Timestamp(now)
    # A moment before it, it is still offered.
    assert offered[0] in starts(fixes.options(v, df, staff, res, plans, today=wed,
                                              now=now - pd.Timedelta(minutes=1))[0])


def test_a_swap_is_never_offered_on_a_booking_that_has_started():
    """Sam on two programs at once: given `now` (Conflicts passes Utah's clock), a swap on a booking that is under
    way or over changes nothing anyone can act on, so none is offered (cp3a #15); a moment before both start, the
    swaps are there."""
    df, staff, res = _two_at_once()
    v = _hit(rules.run_all_checks(df, staff, res, plans=planning.Plans()), "staff_double_booked")
    start = pd.Timestamp(df["start"].min())
    before, _ = fixes.options(v, df, staff, res, planning.Plans(), now=(start - pd.Timedelta(minutes=1)).to_pydatetime())
    assert before and all(r["kind"] == "staff" for f in before for r in f.rows)
    after, _ = fixes.options(v, df, staff, res, planning.Plans(), now=start.to_pydatetime())
    assert after == []
    assert fixes.options(v, df, staff, res, planning.Plans())[0] == before  # no clock given: as before


def test_ways_to_fix_it_never_offers_someone_who_said_they_cant_make_it():
    """Pat said "Can't make it", so the lesson is left with nobody on it. Pat looks free then, but "Add Pat"
    would change nothing: put back on, Pat comes straight off again until they confirm it. Neither an add nor
    a swap names them; everyone else free is still offered."""
    team = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("lee-moss", name="Lee Moss"))
    week = events(ev("AR - Afternoon Group", staff=["pat-ember"], event_id="lesson"),
                  ev("FTB - Morning Club", start="2026-12-09 09:00", end="2026-12-09 10:30", staff=["lee-moss"],
                     event_id="other"))
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "lesson", store.DECLINED)
    plans = planning.Plans.from_store(db)
    merged = planning.merge(week, plans, team)
    lesson = merged.set_index("event_id").loc["lesson"].to_dict() | {"event_id": "lesson"}
    assert lesson["staff"] == [] and planning.UNCOVERED_TAG in lesson["tags"]  # Pat is off it, so it needs someone
    labels = [f.label for f in fixes.add_options(lesson, merged, team, plans)]
    assert labels and "Add Pat Ember" not in labels and "Add Sky Larch" in labels
    # A swap never hands someone a booking they said they can't make: their answer is enough, on it or not.
    other = merged.set_index("event_id").loc["other"].to_dict() | {"event_id": "other"}
    swaps = [p["staff_id"] for p in fixes.free_people(other, merged, team, plans, instead_of="lee-moss", n=10)]
    assert "pat-ember" in swaps  # free at nine, and nothing said about this one
    db.confirm_shift(PM, "", "pat-ember", "other", store.DECLINED)  # phoned in: the manager answers for them
    plans = planning.Plans.from_store(db)
    swaps = [p["staff_id"] for p in fixes.free_people(other, merged, team, plans, instead_of="lee-moss", n=10)]
    assert "pat-ember" not in swaps and "sky-larch" in swaps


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
    everything = tuple(store.FINE_REASONS)  # what Fine as booked offers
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
    assert not rulesettings.may_take_on(LEAD, "vehicle_double_booked", "conflict")  # Lodge & operations' rule
    assert rulesettings.may_take_on(LEAD, "days_off", "conflict")
    # Leadership answers for a program manager's rules too, in every program (Dec 21, 2026).
    assert rulesettings.may_take_on(LEAD, "staff_double_booked", "conflict", ["Equestrian"])
    assert rulesettings.may_take_on(GR, "lodge_turnover", "check")
    assert not rulesettings.may_take_on(GR, "outside_availability", "check")
    assert not rulesettings.may_take_on(GR, "two_departments", "check")
    assert not rulesettings.may_take_on(STAFF, "outside_availability", "check")
    # Approving an exception: only the named approver, on what it answers for.
    assert rulesettings.may_approve(PM, "staff_double_booked", ["Recreation"], ["Recreation"])
    assert not rulesettings.may_approve(PM, "staff_double_booked", ["Equestrian"], ["Recreation"])
    assert rulesettings.may_approve(LEAD, "weekly_hours")
    assert not rulesettings.may_approve(LEAD, "vehicle_double_booked")  # Lodge & operations', as before
    assert rulesettings.may_approve(LODGE, "vehicle_double_booked")
    assert not rulesettings.may_approve(LODGE, "horse_double_booked") and not rulesettings.may_approve(GR, "room_double_booked")
    with pytest.raises(NotAllowed):
        rulesettings.approve(db, LEAD, _conflict("vehicle_double_booked"))
    assert db.rows("overrides").empty
    # Leadership approves a program manager's exceptions too, in every program, and its yes is final: the
    # approval stands at once, under Leadership's name. Changing the rule itself stays with program managers.
    for depts in ((), ["Recreation"], ["Equestrian"]):
        assert rulesettings.may_approve(LEAD, "staff_double_booked", depts), depts
    rulesettings.approve(db, LEAD, _conflict("staff_double_booked"))
    approved = db.rows("overrides").iloc[-1]
    assert approved["status"] == "active" and approved["approved_by_role"] == LEAD
    assert not rulesettings.may_change(LEAD, "staff_double_booked")


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _to_review(at) -> int:
    """How many are yours to decide: the bottom line's first number."""
    found = re.search(r"(\d+) yours to decide", line(at))
    return int(found.group(1)) if found else 0


def _said(at) -> list[str]:
    """The lines saying in place what a click did (assign.done_html; no toast), as words: no icon, no markup."""
    return [html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="rb-ms[^>]*>[^<]*</span>', "", m.value)))
            for m in at.markdown if "rb-done" in m.value]


def _pin_to_the_sample_week(monkeypatch) -> None:
    """The page starts at today: pin today (8:00 AM) to the sample's own week, so the hits these tests pick
    are still ahead whatever the real date is."""
    from datetime import datetime, time

    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


@pytest.mark.parametrize("role", [LEAD, PM])
def test_the_page_leads_with_the_bottom_line(monkeypatch, role):
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    md = [m.value for m in at.markdown]
    [bluf] = [x for x in md if "rb-bluf-line" in x]
    assert re.search(r"\d+ yours to decide in the next 14 days", line(at)), line(at)
    # The list is a real h2 (ui.section), the open conflict's headline a real h3, after the bottom line.
    heading = next(x for x in md if x.startswith("<h2 class='rb-h2'>Yours to decide"))
    title = next(x for x in md if "rb-cp-title" in x)
    assert md.index(bluf) < md.index(heading) < md.index(title) and title.startswith("<h3")
    meta = next(x for x in md if "rb-cp-meta" in x)
    assert "ecide by" in meta and "You decide" in meta
    tabs = [t.label for t in at.tabs]
    assert tabs[0] == "Conflicts" and tabs[1].startswith("Rules")
    # The Rules tab lists every rule in the catalog's groups, the standing exceptions, and (on the shared
    # sample data) that a change there reaches everyone, and how long it lasts.
    labels = [e.label for e in at.expander]
    for ids in rulesettings.GROUPS.values():
        for rid in ids:
            # Each rule a sentence (tests/test_conflict_rules.py), then its Details under its name.
            assert f"Details · {rules.rule_name(rid)}" in labels, rid
    assert "<h2 class='rb-h2'>Standing exceptions</h2>" in md
    standing = next(x for x in md if "rb-standing" in x)
    assert all(html.escape(a.description) in standing for a in catalog.allowed())
    if C.DEMO_STORE == "shared":
        [note] = [x for x in md if "Changes here apply" in x]
        assert ("Changes here apply to everyone using the sample data. Changes last until the sample data starts "
                "over (each night and whenever Roundup is updated)." in note)
        assert "demo" not in note.lower()  # Roundup is a real tool: the word isn't on screen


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
    # Leadership's number reads as text in its sentence: no box (tests/test_conflict_rules.py).
    assert not [n for n in at.number_input if n.key == "rs-weekly_hours-hourly_max"]
    assert at.toggle(key="rs-staff_double_booked-on").disabled
    assert not at.number_input(key="rs-arena_horse_limit-limit").disabled  # Equestrian's own


def test_fine_as_booked_moves_a_conflict_out_of_yours_and_reopen_brings_it_back(monkeypatch):
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    before = _to_review(at)
    ctx = context(at, PM)
    # A staff double-booking in the program manager's own program: it may say so for any of the three reasons.
    h = find_row(at, ctx, lambda r: r["rule_id"] == "staff_double_booked" and r["severity"] == "conflict")
    open_row(at, h)
    assert at.radio(key=f"fab-why-cp{h}").options == list(store.FINE_REASONS)
    at.radio(key=f"fab-why-cp{h}").set_value("They share it")
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    approved = db.rows("overrides").iloc[-1]  # the approver's yes: an exception, with its reason
    assert (approved["status"], approved["reason"]) == ("active", "They share it")
    assert _to_review(at) == before - 1 and h not in [x for x, _ in rows(at)]
    # Listed under Fine as booked, and Withdraw brings it back.
    pick_kind(at, "fine")
    assert h in [x for x, _ in rows(at)]
    open_row(at, h)
    at.button(key=ui.wkey("unapprove", f"cp{h}", hits_by_row(ctx)[h]["key"])).click().run()
    assert errors(at) == [] and _to_review(at) == before
    # The data is wrong is a review (not a problem), and Reopen brings it back.
    pick_kind(at, None)
    open_row(at, h)
    at.radio(key=f"fab-why-cp{h}").set_value("The data is wrong")
    at.button(key=f"fab-save-cp{h}").click().run()
    review = db.rows("reviews").iloc[-1]
    assert (review["state"], review["reason"], review["status"]) == ("not_a_problem", "The data is wrong", "active")
    assert _to_review(at) == before - 1
    pick_kind(at, "fine")
    open_row(at, h)
    at.button(key=f"reopen-cp{h}").click().run()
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
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", GR)
    offered = [str(o) for o in at.pills(key=conflicts.KINDS_KEY).options]
    pick_kind(at, "checks" if any(o.startswith(clash.KIND_WORDS["checks"]) for o in offered) else "waiting")
    assert errors(at) == []
    ctx = context(at, GR)
    by_row = hits_by_row(ctx)
    listed = rows(at)
    assert listed
    # Group reservations answers for no rule, so it clears nothing; it may say it's on a check that isn't
    # about people's time.
    seen = set()
    for h, _ in listed:
        rid = by_row[h]["rule_id"]
        if rid in seen:
            continue
        seen.add(rid)
        open_row(at, h)
        assert errors(at) == [] and open_hit(at) == h
        assert not [r for r in at.radio if r.key and r.key.startswith("fab-why-")]
        takes = {b.key for b in at.button if b.key and b.key.startswith("ioi-save-")}
        check = by_row[h]["severity"] == "check"
        assert (f"ioi-save-cp{h}" in takes) == (check and rid not in rulesettings.PEOPLE_RULES), rid
        # Ready-made fixes weigh colleagues' hours: not worked out for a role that doesn't plan.
        assert not [m for m in at.markdown if "Ways to fix it" in m.value]
        if len(seen) >= 3:
            break
    assert not [b for b in at.button if b.label == "Approve as an exception"]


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


def _ways(at) -> list[str]:
    """Each ready-made fix's name as its row says it ("Move to Van 14"), in order."""
    return [html.unescape(w).replace("\u00a0", " ") for m in at.markdown
            for w in re.findall(r"<div class='rb-way[^']*'><strong>(.*?)</strong>", m.value)]


def test_a_ready_made_fix_is_one_click_and_the_conflict_drops_off(monkeypatch):
    # The sample's planted vehicle clash (Sat Dec 12, 2026) is still ahead in its own week.
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    h = find_row(at, context(at, PM), lambda r: r["rule_id"] == "vehicle_double_booked" and r["severity"] == "conflict")
    open_row(at, h)
    assert errors(at) == []
    assert _ways(at) and _ways(at)[0].startswith("Move to ")
    # A program manager's two buttons, as the Assign form has them: Assign and publish, then Save as a draft.
    go = at.button(key=f"pub-cp{h}-0")
    assert (go.label, go.proto.type, go.proto.icon) == ("Assign and publish", "primary", ":material/publish:")
    buttons = [b for b in at.button if b.key and b.key.startswith(f"fix-cp{h}-")]
    assert buttons and buttons[0].label == "Save as a draft"
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    buttons[0].click().run()
    assert errors(at) == []
    added = db.rows("assignments")
    assert len(added) == before + 1 and added.iloc[-1]["status"] == "draft" and added.iloc[-1]["replaces"]
    assert h not in [x for x, _ in rows(at)]
    assert any("Saved as a draft" in x for x in _said(at)) and not at.toast


def test_a_program_manager_can_assign_and_publish_a_ready_made_fix(monkeypatch):
    """Conflicts' fixes were only drafts while Details published: a program manager's Assign and publish puts the
    fix in place now, published under their role, as the Assign form's does."""
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    h = find_row(at, context(at, PM), lambda r: r["rule_id"] == "vehicle_double_booked" and r["severity"] == "conflict")
    open_row(at, h)
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    at.button(key=f"pub-cp{h}-0").click().run()
    assert errors(at) == []
    added = db.rows("assignments")
    assert len(added) == before + 1
    row = added.iloc[-1]
    assert (row["status"], row["created_by_role"]) == ("published", PM) and row["replaces"]
    assert h not in [x for x, _ in rows(at)]
    # Said in the row's place: settled, where it shows, and Undo.
    assert any("Settled:" in x or "Published: it's on Home and the Calendar now." in x for x in _said(at))
    assert not at.toast
    assert [b for b in at.button if b.key == f"ccundo-cp{h}"]


def test_leadership_s_ready_made_fix_is_published_at_once(monkeypatch):
    """The owner, Dec 21, 2026: Leadership fixes problems the way a program manager does, and its yes is final.
    The same click puts the fix in place, published, with nothing left to publish on Assignments."""
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    h = find_row(at, context(at, LEAD), lambda r: r["rule_id"] == "vehicle_double_booked" and r["severity"] == "conflict")
    open_row(at, h)
    assert errors(at) == []
    buttons = [b for b in at.button if b.key and b.key.startswith(f"fix-cp{h}-")]
    assert _ways(at) and _ways(at)[0].startswith("Move to ")
    assert buttons and buttons[0].label == "Assign and publish" and not buttons[0].disabled
    assert buttons[0].help.startswith("Puts this in place now")
    assert not [b for b in at.button if b.key and b.key.startswith(f"pub-cp{h}-")]  # one click: its yes is final
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    buttons[0].click().run()
    assert errors(at) == []
    added = db.rows("assignments")
    assert len(added) == before + 1
    row = added.iloc[-1]
    assert (row["status"], row["created_by_role"]) == ("published", LEAD) and row["replaces"]
    log = db.rows("audit_log")
    assert list(log.tail(2)["action"]) == ["added", "published"] and set(log.tail(2)["role"]) == {LEAD}
    assert h not in [x for x, _ in rows(at)]
    assert not any("Saved as a draft" in x for x in _said(at)) and not at.toast


@pytest.mark.parametrize("role", [PM, LEAD])
def test_review_the_draft_opens_assignments_on_its_drafts_tab(monkeypatch, role):
    # The sample has a conflict a Roundup draft is part of: its link opens Assignments on Drafts.
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    ctx = context(at, role)
    drafts = ctx.draft_ids
    h = find_row(at, ctx, lambda r: bool(drafts & set(r["event_ids"])))
    assert h, "the seed plants a draft in a conflict"
    open_row(at, h)
    links = [link.proto for link in at.main.get("page_link")
             if str(link.proto.label) == "Review the draft on Assignments"]
    assert links and {(p.page, p.query_string) for p in links} == {("assign", "tab=drafts")}


def test_ways_to_fix_it_counts_from_now_and_is_worked_out_again_each_quarter_hour(monkeypatch):
    """Conflicts passes Utah's clock (todo.now_for) to fixes.options, so a move never goes to a block that has
    started; the fixes it keeps are worked out again once the clock reaches the next quarter hour."""
    from datetime import datetime, time

    from roundup import data
    _pin_to_the_sample_week(monkeypatch)
    clock = {"now": datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8))}
    monkeypatch.setattr(data, "mountain_now", lambda: clock["now"])
    asked, real = [], fixes.options

    def options(*args, **kw):
        asked.append(kw.get("now"))
        return real(*args, **kw)
    monkeypatch.setattr(fixes, "options", options)
    at = run_page(monkeypatch, "conflicts", PM)
    h = find_row(at, context(at, PM), lambda r: r["rule_id"] == "vehicle_double_booked" and r["severity"] == "conflict")
    asked.clear()
    open_row(at, h)
    assert errors(at) == [] and asked == [clock["now"]]
    first = clock["now"]
    clock["now"] = datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8, 10))  # the same quarter hour: kept
    at.run()
    assert errors(at) == [] and asked == [first]
    clock["now"] = datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8, 15))  # the next one: worked out again
    at.run()
    assert errors(at) == [] and asked == [first, clock["now"]]


# ---------------------------------------------------------------------------
# Follow-ups (W4-B): changed hits reopen, rights follow My programs, moves waiting on another system,
# tiles, overdue by the clock, rule labels, list settings as sets
# ---------------------------------------------------------------------------
WEEK = (date(2026, 12, 7), date(2026, 12, 13))


def _hours_week(hours_per_day: int) -> pd.DataFrame:
    """An hourly group facilitator on 5 shifts of `hours_per_day` hours in the week of Mon Dec 7."""
    return events(*_week_of_shifts("gf", 5, hours_per_day))


def test_a_review_stops_applying_once_its_hit_changes():
    staff, res = staff_df(person("gf", role="group facilitator")), resources_df()
    found = rules.run_all_checks(_hours_week(9), staff, res, WEEK)  # 45 hours: over 41
    hit = _hit(found, "weekly_hours")
    db = fresh()
    rulesettings.review(db, LEAD, hit, "not_a_problem", "Fine as booked")
    kept = db.rows("reviews").iloc[-1]  # the hit's key, and what the reviewer saw in a column of its own
    assert (kept["violation_key"], kept["fingerprint"]) == (hit["key"], rulesettings.fingerprint(hit))
    reviews = planning.Plans.from_store(db).reviews
    same = rulesettings.apply_reviews(found, reviews).set_index("key").loc[hit["key"]]
    assert same["severity"] == "cleared" and same["review_state"] == "not_a_problem"
    # The same person and week (the same key), 50 hours now: the review saw 45, so the hit counts again.
    later = rules.run_all_checks(_hours_week(10), staff, res, WEEK)
    assert hit["key"] in set(later["key"])
    changed = rulesettings.apply_reviews(later, reviews).set_index("key").loc[hit["key"]]
    assert changed["severity"] == "conflict" and changed["review_state"] == rulesettings.CHANGED
    assert changed["reviewed_by"] == LEAD and changed["review_note"] == "Not a problem"
    # Reopen still finds the review by its key.
    assert rulesettings.reopen(db, LEAD, hit, "conflict") == 1


def test_a_fingerprint_skips_words_that_change_by_themselves_and_older_reviews_still_apply():
    base = {"rule_id": "volunteer_unfilled", "event_ids": ("e1",), "subject": "EAL - Demo Lesson",
            "message": "“EAL - Demo Lesson” (Wed Dec 9, 9:00–10:00 AM) still needs 2 volunteers, in 3 days."}
    assert rulesettings.fingerprint(base) == rulesettings.fingerprint(
        {**base, "message": base["message"].replace("in 3 days", "tomorrow")})
    assert rulesettings.fingerprint(base) != rulesettings.fingerprint(
        {**base, "message": base["message"].replace("2 volunteers", "1 volunteer")})
    # A review saved before fingerprints (a plain key) applies as it always did.
    df, staff, res = _two_at_once()
    found = rules.run_all_checks(df, staff, res)
    key = _hit(found, "staff_double_booked")["key"]
    old = pd.DataFrame([{"id": 1, "violation_key": key, "rule_id": "staff_double_booked", "state": "not_a_problem",
                         "reason": "Fine as booked", "note": "", "reviewed_by_role": PM, "status": "active",
                         "created_at": "2026-12-08T09:00:00"}])
    assert rulesettings.apply_reviews(found, old).set_index("key").loc[key, "severity"] == "cleared"


def test_the_page_says_a_reviewed_hit_changed_and_counts_it_again(monkeypatch):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    before = _to_review(at)
    ctx = context(at, PM)
    h = find_row(at, ctx, lambda r: r["rule_id"] == "staff_double_booked" and r["severity"] == "conflict")
    open_row(at, h)
    at.radio(key=f"fab-why-cp{h}").set_value("The data is wrong")
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == [] and _to_review(at) == before - 1
    # The hit changes after the review: here, the fingerprint the review kept no longer matches it.
    db = at.session_state["_rb_store_sample"]
    row = db.rows("reviews").iloc[-1]
    key, _ = rulesettings.split_key(row["violation_key"])
    db.update("reviews", int(row["id"]), PM, "Invented for a test",
              violation_key=f"{key}{rulesettings.FP_MARK}{'0' * 12}")
    at.run()
    assert errors(at) == [] and _to_review(at) == before
    pick_kind(at, None)
    open_row(at, h)
    page = " ".join(m.value for m in at.markdown if "rb-note" in m.value)
    assert "Changed since it was reviewed" in page and "marked not a problem by Program manager" in page
    assert f"reopen-cp{h}" not in {b.key for b in at.button}  # nothing stands to reopen: it's open already
    assert at.radio(key=f"fab-why-cp{h}") is not None


def test_a_program_manager_decides_only_on_their_own_programs():
    # A hit whose programs aren't known: the rule's own programs stand in; a rule for every program then needs
    # a manager of every program.
    assert rulesettings.answers_for(PM, "horse_double_booked", (), ["Equestrian"])
    assert not rulesettings.answers_for(PM, "horse_double_booked", (), ["Recreation"])
    assert not rulesettings.answers_for(PM, "staff_double_booked", (), ["Recreation"])
    assert rulesettings.answers_for(PM, "staff_double_booked", (), ())  # My programs: every program
    assert rulesettings.clear_reasons(PM, "staff_double_booked", "conflict", (), ["Recreation"]) == ()
    assert not rulesettings.may_approve(PM, "staff_double_booked", (), ["Recreation"])
    # A review keeps only the role, so another program's manager can't reopen it.
    db = fresh()
    hit = _conflict("staff_double_booked")
    rulesettings.review(db, PM, hit, "not_a_problem", "Fine as booked", departments=["Equestrian"], mine=["Equestrian"])
    assert not rulesettings.may_reopen(PM, "staff_double_booked", "conflict", PM, ["Equestrian"], ["Recreation"])
    with pytest.raises(NotAllowed):
        rulesettings.reopen(db, PM, hit, "conflict", departments=["Equestrian"], mine=["Recreation"])
    assert rulesettings.reopen(db, PM, hit, "conflict", departments=["Equestrian"], mine=["Equestrian"]) == 1
    # Any other role is one team: the role that said it's on it may reopen that.
    assert rulesettings.may_reopen(GR, "lodge_turnover", "check", GR, state="in_hand")


def test_a_not_a_problem_is_reopened_only_by_a_role_that_may_clear_it():
    # A Recreation program manager can't reopen an Equestrian manager's "Not a problem" on a horse's work
    # limit (a check, so any role that reviews may say "I'm on it" on it, but not undo another team's call).
    db = fresh()
    eq = {"departments": ["Equestrian"], "mine": ["Equestrian"]}
    horse = _conflict("horse_work_limit", "check")
    rulesettings.review(db, PM, horse, "not_a_problem", "Fine as booked", **eq)
    assert not rulesettings.may_clear(PM, "horse_work_limit", "check", "", ["Equestrian"], ["Recreation"])
    with pytest.raises(NotAllowed):
        rulesettings.reopen(db, PM, horse, "check", departments=["Equestrian"], mine=["Recreation"])
    assert rulesettings.reopen(db, PM, horse, "check", **eq) == 1
    # Group reservations sees lodge stays, but can't reopen the Lodge team's "Not a problem" on a turnover.
    turnover = _conflict("lodge_turnover", "check")
    rulesettings.review(db, LODGE, turnover, "not_a_problem", "Fine as booked")
    with pytest.raises(NotAllowed):
        rulesettings.reopen(db, GR, turnover, "check")
    assert rulesettings.reopen(db, LODGE, turnover, "check") == 1
    # An "I'm on it" on a check: anyone who may take it on may reopen it, as before.
    rulesettings.review(db, "Volunteer team", turnover, "in_hand")
    assert rulesettings.reopen(db, GR, turnover, "check") == 1
    assert list(db.rows("reviews")["status"]) == ["reopened", "reopened", "reopened"]
    # The page asks with the review's state: Leadership may reopen either kind.
    assert rulesettings.may_reopen(LEAD, "lodge_turnover", "check", LODGE, state="not_a_problem")
    assert not rulesettings.may_reopen(GR, "lodge_turnover", "check", LODGE, state="not_a_problem")
    assert rulesettings.may_reopen(GR, "lodge_turnover", "check", "Volunteer team", state="in_hand")


def _moved_with_a_copy_left(status: str = "published", *others: str):
    """Programs in one Winter block (the limit is 2): a calendar entry and its Salesforce copy, plus IC and FTB
    (and `others`). A move of the calendar entry to the next block is in Roundup; the copy still has the old
    time. Returns (the schedule with the move in, plans, staff, resources, the hits)."""
    from tests.conftest import WED
    cal = ev("AR - Sample Club", event_id="cal")
    copy = ev("AR - Sample Club", event_id="copy", source="portal", event_type="offering")
    rest = [ev(title, event_id=f"p{i}") for i, title in enumerate(("IC - Demo Climbers", "FTB - Demo Riders", *others))]
    move = {"id": 1, "event_id": "cal", "kind": planning.MOVE, "status": status,
            "value": planning.span_text(f"{WED} 14:15", f"{WED} 15:30"),
            "replaces": planning.span_text(f"{WED} 12:45", f"{WED} 14:00")}
    plans = planning.Plans(assignments=pd.DataFrame([move]))
    staff, res = staff_df(person("sam")), resources_df()
    merged = planning.merge(events(cal, copy, *rest), plans, staff)
    return merged, plans, staff, res, rules.run_all_checks(merged, staff, res, plans=plans)


def test_a_published_move_waiting_on_another_system_is_in_hand_and_the_card_says_so():
    from roundup.views import conflicts
    merged, plans, staff, res, found = _moved_with_a_copy_left()
    hit = next(r for r in found.to_dict("records") if r["rule_id"] == "block_capacity")
    assert "copy" in hit["event_ids"] and "cal" not in hit["event_ids"]
    w = fixes.waiting_on(hit, merged, plans)
    assert w["source"] == "portal" and w["title"] == "AR - Sample Club"
    assert w["to"][0] == pd.Timestamp("2026-12-09 14:15")
    # Once Salesforce has the new time, two programs are left in the block: the move settles it.
    marked = fixes.mark_waiting(found, merged, plans, staff, res).set_index("key").loc[hit["key"]].to_dict()
    assert marked["review_state"] == fixes.WAITING and marked["severity"] == "conflict"
    assert conflicts._bucket(marked) == "In hand"
    assert conflicts._waiting_head(w) == "Move “Archery · Sample Club” to Wed Dec 9, 2:15 PM–3:30 PM in Salesforce too"
    line = conflicts._review_line({**marked, "waiting": w})
    assert "Waiting for Salesforce:" in line and "(published)" in line and "until Salesforce has the new time" in line
    # A draft move isn't published: nothing waits on it, the hit stays to review.
    merged, plans, staff, res, found = _moved_with_a_copy_left("draft")
    assert fixes.mark_waiting(found, merged, plans, staff, res).equals(found)


def test_a_move_that_wont_settle_a_hit_leaves_it_to_review():
    from roundup.views import conflicts
    from tests.conftest import SAT, WED
    # Four programs in a block that allows two, and a move that helps but doesn't settle it: once Salesforce
    # has the new time, three are left. Nothing is waiting: the hit stays to review.
    merged, plans, staff, res, found = _moved_with_a_copy_left("published", "CY - Demo Riders")
    hit = next(r for r in found.to_dict("records") if r["rule_id"] == "block_capacity")
    assert "copy" in hit["event_ids"] and fixes.waiting_on(hit, merged, plans) is not None
    row = fixes.mark_waiting(found, merged, plans, staff, res).set_index("key").loc[hit["key"]].to_dict()
    assert row["review_state"] == "" and conflicts._bucket(row) == "To review"
    # A problem the new time doesn't touch: Paddle Sports on a Saturday, moved to another block that Saturday.
    cal = ev("PS - Demo Paddlers", start=f"{SAT} 12:45", end=f"{SAT} 14:00", event_id="cal")
    copy = ev("PS - Demo Paddlers", start=f"{SAT} 12:45", end=f"{SAT} 14:00", event_id="copy", source="portal",
              event_type="offering")
    plans = planning.Plans(assignments=pd.DataFrame([{
        "id": 1, "event_id": "cal", "kind": planning.MOVE, "status": "published",
        "value": planning.span_text(f"{SAT} 14:15", f"{SAT} 15:30"),
        "replaces": planning.span_text(f"{SAT} 12:45", f"{SAT} 14:00")}]))
    merged = planning.merge(events(cal, copy), plans, staff)
    found = rules.run_all_checks(merged, staff, res, plans=plans)
    hit = next(r for r in found.to_dict("records") if r["rule_id"] == "weekdays_only" and r["event_ids"] == ("copy",))
    assert fixes.mark_waiting(found, merged, plans, staff, res).set_index("key").loc[hit["key"], "review_state"] == ""
    # Volunteers still needed on the copy left behind: a move never brings volunteers, even one that takes the
    # lesson out of the days the check looks at.
    cal = ev("AR - Sample Club", event_id="cal", notes="Volunteers: 2 needed")
    sf = ev("AR - Sample Club", event_id="sf", source="portal", event_type="offering")
    plans = planning.Plans(assignments=pd.DataFrame([{
        "id": 1, "event_id": "sf", "kind": planning.MOVE, "status": "published",
        "value": planning.span_text("2026-12-14 12:45", "2026-12-14 14:00"),
        "replaces": planning.span_text(f"{WED} 12:45", f"{WED} 14:00")}]))
    merged = planning.merge(events(cal, sf), plans, staff)
    wed = date(2026, 12, 9)
    found = rules.run_all_checks(merged, staff, res, plans=plans, today=wed)
    hit = next(r for r in found.to_dict("records") if r["rule_id"] == "volunteer_unfilled")
    assert hit["event_ids"] == ("cal",) and fixes.waiting_on(hit, merged, plans) is not None
    marked = fixes.mark_waiting(found, merged, plans, staff, res, wed).set_index("key")
    assert marked.loc[hit["key"], "review_state"] == ""


def test_overdue_goes_by_the_time_of_day():
    from types import SimpleNamespace

    from roundup.views import conflicts
    df, staff, res = _two_at_once()  # both on Wed Dec 9 from 12:45 PM
    hit = _hit(rules.run_all_checks(df, staff, res), "staff_double_booked")
    ctx = SimpleNamespace(by_id={e["event_id"]: e for e in df.to_dict("records")}, snap=SimpleNamespace(staff=staff))
    wed = date(2026, 12, 9)
    assert not conflicts._due(hit, ctx, wed, pd.Timestamp("2026-12-09 12:00").to_pydatetime())[2]
    assert conflicts._due(hit, ctx, wed, pd.Timestamp("2026-12-09 13:00").to_pydatetime())[2]  # past 12:45 PM
    # A decide-by with no time of day is overdue once its day is over.
    weekly = {"rule_id": "days_off", "date": date(2026, 12, 7), "subject": "Gf", "event_ids": (), "recommendation": ""}
    assert not conflicts._due(weekly, ctx, date(2026, 12, 7), pd.Timestamp("2026-12-07 15:00").to_pydatetime())[2]


def test_a_weekly_hit_is_due_at_the_next_booking_that_hasnt_started():
    from types import SimpleNamespace

    from roundup.views import conflicts
    # A group facilitator on 9:00 AM to 7:00 PM shifts, Monday to Saturday: 60 hours, over the weekly limit.
    shifts = [ev("Shift", start=f"2026-12-{d:02d} 09:00", end=f"2026-12-{d:02d} 19:00", event_type="staff shift",
                 code="", staff=["gf"], event_id=f"s{d}") for d in range(7, 13)]
    df, staff = events(*shifts), staff_df(person("gf", role="group facilitator"))
    hit = _hit(rules.run_all_checks(df, staff, resources_df(), WEEK), "weekly_hours")
    ctx = SimpleNamespace(by_id={e["event_id"]: e for e in df.to_dict("records")}, snap=SimpleNamespace(staff=staff))
    fri, sat = date(2026, 12, 11), date(2026, 12, 12)

    def due(day, clock):
        return conflicts._due(hit, ctx, day, pd.Timestamp(f"{day} {clock}").to_pydatetime())
    # Friday's shift has started: Saturday's is the last chance, so it isn't overdue yet.
    for clock in ("10:00", "15:00", "20:00"):
        _, text, overdue = due(fri, clock)
        assert (text, overdue) == ("Sat Dec 12, 9:00 AM", False), clock
    assert due(fri, "08:00")[1:] == ("Fri Dec 11, 9:00 AM", False)  # before Friday's shift starts
    # Once the week's last shift has started, nothing is left to change: due by Sunday, not overdue.
    assert due(sat, "10:00")[1:] == ("Sun Dec 13", False)


def test_the_kinds_count_what_they_list_and_the_bottom_line_counts_all(monkeypatch):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    bluf = line(at)
    options = list(at.pills(key=conflicts.KINDS_KEY).options)
    assert options
    for option in options[:3]:
        words, n = re.match(r"^(.*)\u00a0(\d+)$", str(option)).groups()
        pick_kind(at, next(k for k, w in clash.KINDS if w == words))
        assert errors(at) == []
        assert list_title(at) == f"{words} ({n})"  # the pill counts what picking it lists
        assert len(rows(at)) == min(int(n), conflicts.ROWS)
        assert line(at) == bluf  # the bottom line counts every kind


def test_a_rule_label_shows_the_numbers_in_effect(monkeypatch):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    at.session_state["rs-x-days_off"] = True
    at.run()
    at.number_input(key="rs-days_off-min_per_week").set_value(3)
    at.button(key="rs-days_off-save").click().run()
    assert errors(at) == []
    # The note that it saved names the rule with the number just saved, too.
    assert _said(at) == ["Saved: “Fewer than 3 days off”. Every page uses it now."] and not at.toast
    at.run()
    assert errors(at) == []
    assert "Details · Fewer than 3 days off" in [e.label for e in at.expander]
    assert not any("Fewer than 2 days off" in e.label for e in at.expander)
    # Its description still gives NAC's numbers ("at least two days off"): it says so, and points to the change.
    at.session_state["rs-x-days_off"] = True
    at.run()
    assert any("This describes the rule as NAC set it." in c.value for c in at.caption)


def test_reordering_a_list_setting_is_not_a_change():
    import json
    codes = list(catalog.default_setting("weekdays_only", "codes"))
    assert len(codes) > 1
    db = fresh()
    assert rulesettings.save(db, PM, "weekdays_only", settings={"codes": list(reversed(codes))}) is None
    assert rulesettings.overrides(planning.Plans.from_store(db)) == {} and db.rows("rule_settings").empty
    # A row saved in another order reads as no change either.
    db.add("rule_settings", PM, "Invented for a test", rule_id="weekdays_only", enabled=1, severity="",
           settings=json.dumps({"codes": list(reversed(codes))}), note="", changed_by_role=PM, status="active")
    assert rulesettings.overrides(planning.Plans.from_store(db)) == {}
    # Picking fewer is a change.
    rulesettings.save(db, PM, "weekdays_only", settings={"codes": codes[:1]})
    assert rulesettings.overrides(planning.Plans.from_store(db))["weekdays_only"]["settings"] == {"codes": codes[:1]}
