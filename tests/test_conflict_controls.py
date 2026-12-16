"""The Conflicts page as the place conflicts are decided (Dec 16, 2026): rules changed on the page, reviews
(I'm on it, Not a problem), swaps and moves, ready-made fixes, and who may do what. Invented data only; the
page tests run in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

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
def test_who_may_review_change_rules_and_approve():
    for role in (LEAD, PM, "Volunteer team", "Lodge & operations", "Group reservations"):
        assert store.can(role, "review"), role
    for role in (LEAD, PM, "Lodge & operations", "Volunteer team"):
        assert store.can(role, "rules") and store.can(role, "overrides"), role
    for role in (STAFF, "Volunteer", C.DISPLAY_ROLE):
        assert not store.can(role, "review") and not store.can(role, "rules") and not store.can(role, "overrides")
    assert not store.can("Group reservations", "rules")
    # Which rules: Leadership any; the others only the rules whose exceptions they approve.
    assert rulesettings.may_change(LEAD, "vehicle_double_booked") and rulesettings.may_change(LEAD, "weekly_hours")
    assert rulesettings.may_change("Lodge & operations", "vehicle_double_booked")
    assert not rulesettings.may_change("Lodge & operations", "staff_double_booked")
    assert rulesettings.may_change(PM, "horse_work_limit") and not rulesettings.may_change(PM, "weekly_hours")
    assert rulesettings.may_change("Volunteer team", "volunteer_unfilled")
    assert not rulesettings.may_change("Group reservations", "volunteer_unfilled")
    assert not rulesettings.may_change(LEAD, "export_stale")  # Prepare files enforces it
    db = fresh()
    with pytest.raises(NotAllowed):
        rulesettings.save(db, PM, "weekly_hours", settings={"hourly_max": 38})
    with pytest.raises(NotAllowed):
        db.add("reviews", STAFF, "No", violation_key="k", rule_id="x", state="in_hand", reviewed_by_role=STAFF)
    assert db.rows("rule_settings").empty and db.rows("reviews").empty


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _cards(at) -> list[tuple[str, str]]:
    """(anchor, the card's markdown) for every card drawn."""
    return [(h, m.value) for m in at.markdown for h in re.findall(r"id='rb-c-([0-9a-f]+)'", m.value)]


def _to_review(at) -> int:
    tiles = next(m.value for m in at.markdown if "rb-kpis" in m.value)
    return int(re.search(r"rb-kpi-n'>(\d+)</span><span class='rb-kpi-label'>[^<]*To review", tiles).group(1))


@pytest.mark.parametrize("role", [LEAD, PM])
def test_the_page_leads_with_the_bottom_line(monkeypatch, role):
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    bluf = [m.value for m in at.markdown if "rb-bluf" in m.value]
    assert len(bluf) == 1
    assert re.search(r"\d+ conflicts? needs? a decision\.", bluf[0]) and "Start with" in bluf[0]
    assert "Fix first" in bluf[0] and "Decided by: " in bluf[0]
    # Every card leads with what to do, by when, and who decides.
    cards = _cards(at)
    assert cards and all("Decide " in body and "rb-cc-title" in body for _, body in cards)
    tabs = [t.label for t in at.tabs]
    assert tabs[0] == "Conflicts & checks" and tabs[1].startswith("Rules")
    # The Rules tab lists every rule in the catalog's groups.
    labels = [e.label for e in at.expander]
    for ids in rulesettings.GROUPS.values():
        for rid in ids:
            assert any(x.startswith(catalog.rule(rid).name) for x in labels), rid


def test_a_program_manager_changes_a_rule_they_approve(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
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
    # A rule whose exceptions Leadership approves stays read-only for a program manager.
    at.session_state["rs-x-weekly_hours"] = True
    at.run()
    assert not [b for b in at.button if b.key == "rs-weekly_hours-save"]
    assert at.number_input(key="rs-weekly_hours-hourly_max").disabled


def test_not_a_problem_moves_an_item_out_of_to_review(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    before = _to_review(at)
    h, _ = _cards(at)[0]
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


def test_a_ready_made_fix_is_one_click_and_the_conflict_drops_off(monkeypatch):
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
