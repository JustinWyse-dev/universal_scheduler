"""Speed without changing an answer: the store's fingerprint is worked out only after a write, the rules only
for the days, weeks and resources that changed (roundup/rulecache.py), Booking only for its open tab, and
Altair only when a chart is drawn. Invented data only (the sample files and store); nothing here reads
data/raw/."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from roundup import catalog, data, planning, rulecache, rules
from roundup import config as C
from roundup import store as rstore

from .conftest import WED

PM = "Program manager"
LEAD = "Leadership"
TODAY = date(2026, 12, 15)  # "today" for the rules: a day in the sample's weeks, never the computer's clock
# What tests/test_rules.py expects the sample to plant (test_sample_snapshot_has_planted_violations and
# test_sample_plants_each_department_check).
PLANTED = ("double_booked_program", "bike_sharing", "program_vs_session", "block_capacity", "time_blocks",
           "weekdays_only", "oc_groups_by_request", "staff_double_booked", "weekly_hours", "days_off",
           "specialist_hours", "vehicle_double_booked", "room_double_booked", "arena_horse_limit", "equipment_pool",
           "lodge_turnover", "two_departments", "volunteer_unfilled")
RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")


# ---------------------------------------------------------------------------
# The store's fingerprint (what the merged schedule is cached on)
# ---------------------------------------------------------------------------
def test_fingerprint_is_not_worked_out_again_when_nothing_was_written(monkeypatch):
    db = rstore.Store.open("sample")
    first = db.fingerprint()
    reads: list[str] = []
    rows = rstore.Store.rows
    monkeypatch.setattr(rstore.Store, "rows", lambda self, table, **where: reads.append(table) or rows(self, table, **where))
    assert db.fingerprint() == first and db.fingerprint() == first
    assert reads == []  # nothing written: no table read again
    db.add("duties", PM, "Barn chores", title="Barn chores", kind="barn", day=WED, start_time="07:30",
           end_time="09:00", status="draft")
    second = db.fingerprint()
    assert second != first and reads  # a write: worked out again, and it changed
    assert db.last_change()  # the TV board's "Last change in Roundup" still sees it
    reads.clear()
    assert db.fingerprint() == second and reads == []


def test_fingerprint_follows_rows_loaded_without_a_version_bump():
    db = rstore.Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    before, version = db.fingerprint(), db.version()
    db.load_seed({"horses": [{"name": "Comet", "status": "active", "daily_limit": 3, "weekly_limit": 12}]})
    assert db.version() == version and db.fingerprint() != before


def test_fingerprint_follows_a_write_that_skipped_the_version():
    db = rstore.Store.open("sample")
    row = db.add("duties", PM, "Barn chores", title="Barn chores", kind="barn", day=WED, start_time="07:30",
                 end_time="09:00", status="draft")
    before, version = db.fingerprint(), db.version()
    with db._lock:  # straight to the table, as a migration or a test might: no version bump
        db.conn.execute("UPDATE duties SET end_time = '10:00' WHERE id = ?", (row,))
    assert db.version() == version and db.fingerprint() != before


# ---------------------------------------------------------------------------
# Rule results: kept parts give exactly the answer of every check over everything
# ---------------------------------------------------------------------------
def _from_scratch(events, staff, resources, window, plans=None) -> pd.DataFrame:
    """Every check over the whole schedule, no kept results: the answer to match."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rulecache, "ENABLED", False)
        return rules.run_all_checks(events, staff, resources, window, plans=plans, today=TODAY)


def _same_answer(snap, plans=None) -> pd.DataFrame:
    """The rules with kept results, checked against a run from scratch. Returns the results."""
    if plans is None:
        args = (snap.events, snap.staff, snap.resources, snap.window)
        with catalog.using({}):  # NAC's rules as the catalog has them, as the app's first load
            got, want = rules.run_all_checks(*args, today=TODAY), _from_scratch(*args)
    else:
        merged = planning.merge(snap.events, plans, snap.staff)
        args = (merged, snap.staff, planning.resources_with(snap.resources, merged, plans), snap.window)
        got, want = rules.run_all_checks(*args, plans=plans, today=TODAY), _from_scratch(*args, plans=plans)
    assert rulecache.STATS["fallbacks"] == 0  # the parts were used, not skipped
    pd.testing.assert_frame_equal(got, want, check_exact=True)
    return got


def _lessons(snap) -> pd.DataFrame:
    ev = snap.events
    return ev[(ev["event_type"] == "individual lesson") & (ev["status"] != "cancelled") & ~ev["all_day"]
              ].sort_values(["start", "event_id"])


def _free(snap, event) -> str:
    """An instructor who isn't on the event."""
    teachers = snap.staff[snap.staff["role"] == "instructor"]["staff_id"].tolist()
    return next(s for s in teachers if s not in event["staff"])


def _span(start, end) -> str:
    return f"{start.isoformat(timespec='minutes')}/{end.isoformat(timespec='minutes')}"


def _reset_stats() -> None:
    for k in rulecache.STATS:
        rulecache.STATS[k] = 0


def test_kept_rule_results_match_every_check_run_from_scratch(sample_snapshot):
    """The golden test: a cold start, then one change after another in Roundup's store, each worked out from
    the parts kept so far, gives exactly the full run's answer, as planners and as everyone else see it."""
    snap = sample_snapshot
    lessons = _lessons(snap)
    staffed = lessons[lessons["staff"].apply(len) > 0]
    db = rstore.Store.open("sample")
    rulecache.clear()

    base = _same_answer(snap)  # cold: every check run once over everything, its hits shared out to the parts
    assert set(PLANTED) <= set(base["rule_id"]) and {"conflict", "check"} <= set(base["severity"])
    for plans in (planning.Plans.from_store(db), planning.Plans.from_store(db).published_only()):
        _same_answer(snap, plans)  # the demo store's seed: availability, duties and drafts

    # One instructor put on one lesson: only the parts holding that lesson are worked out again.
    one = lessons.iloc[len(lessons) // 2]
    db.add("assignments", PM, "t", event_id=one["event_id"], kind="staff", value=_free(snap, one),
           status="published", created_by_role=PM)
    _reset_stats()
    _same_answer(snap, planning.Plans.from_store(db))
    worked_out = rulecache.STATS["worked_out"]
    assert rulecache.STATS["whole_runs"] == 0 and 0 < worked_out <= len(rules.CHECKS) + 3, rulecache.STATS
    assert rulecache.STATS["reused"] > 10 * worked_out, rulecache.STATS

    # A swap, a "can't make it", two drafts, a duty and a move.
    swap = staffed.iloc[len(staffed) // 3]
    db.add("assignments", PM, "t", event_id=swap["event_id"], kind="staff", value=_free(snap, swap),
           status="published", created_by_role=PM, replaces=swap["staff"][0])
    declined = staffed.iloc[len(staffed) // 2]
    db.confirm_shift(PM, "", declined["staff"][0], declined["event_id"], rstore.DECLINED)
    for i in (3, len(lessons) - 4):
        ev = lessons.iloc[i]
        db.add("assignments", PM, "t", event_id=ev["event_id"], kind="staff", value=_free(snap, ev), status="draft",
               created_by_role=PM)
    db.add("duties", PM, "t", title="Barn chores", kind="barn", department="Equestrian", day="2026-12-10",
           start_time="07:00", end_time="09:30", staff_id=_free(snap, swap), location="", status="published",
           created_by_role=PM)
    moved = lessons.iloc[len(lessons) // 4]
    db.add("assignments", PM, "t", event_id=moved["event_id"], kind="move",
           value=_span(moved["start"] + pd.Timedelta(hours=2), moved["end"] + pd.Timedelta(hours=2)),
           replaces=_span(moved["start"], moved["end"]), status="published", created_by_role=PM)
    plans = planning.Plans.from_store(db)
    _same_answer(snap, plans)
    _same_answer(snap, plans.published_only())  # drafts are seen only by roles that can publish them

    # A day off and usual hours (the availability checks), then a horse resting (the horse checks).
    away = staffed.iloc[2 * len(staffed) // 3]
    db.add("availability_exceptions", PM, "t", staff_id=away["staff"][0], day=away["start"].date().isoformat(),
           kind="off", status="approved", proposed_by_role=PM)
    for weekday in range(5):
        db.add("availability_patterns", PM, "t", staff_id=_free(snap, away), weekday=weekday, start_time="09:00",
               end_time="12:00", effective_from="2026-11-01", status="approved", proposed_by_role=PM)
    _same_answer(snap, planning.Plans.from_store(db))
    horses = set(snap.resources.loc[snap.resources["resource_type"] == "horse", "name"])
    ridden = [(e["start"].date(), h) for e in snap.events.to_dict("records") for h in e["equipment"] if h in horses]
    day, horse = ridden[len(ridden) // 2]
    db.add("horse_unavailable", PM, "t", horse=horse, first_day=day.isoformat(),
           last_day=(day + timedelta(days=2)).isoformat(), reason="Rest day", created_by_role=PM)
    _same_answer(snap, planning.Plans.from_store(db))

    # Conflicts > Rules: a setting changed, a rule turned off, one made a check. Every part is worked out again.
    for rule_id, enabled, severity, settings in (("days_off", 1, "", {"min_per_week": 1}),
                                                 ("time_blocks", 0, "", {}), ("block_capacity", 1, "check", {})):
        db.add("rule_settings", LEAD, "t", check=False, rule_id=rule_id, enabled=enabled, severity=severity,
               settings=json.dumps(settings), note="", changed_by_role=LEAD, status="active")
    found = _same_answer(snap, planning.Plans.from_store(db))

    # An exception approved and a hit called not a problem.
    conflict = found[found["severity"] == "conflict"].iloc[0]
    db.add("overrides", PM, "t", check=False, violation_key=conflict["key"], rule_id=conflict["rule_id"],
           details="", approved_by_role=PM, status="active")
    hit = found[found["severity"] == "check"].iloc[0]
    db.add("reviews", LEAD, "t", check=False, violation_key=hit["key"], rule_id=hit["rule_id"],
           state="not_a_problem", reason="Fine as booked", note="", reviewed_by_role=LEAD, status="active")
    found = _same_answer(snap, planning.Plans.from_store(db))
    assert {"approved", "cleared"} <= set(found["severity"])


@pytest.mark.parametrize("share", [0.0, 1.0])
def test_parts_worked_out_one_by_one_or_all_at_once_agree(sample_snapshot, monkeypatch, share):
    """0: any part missing runs the check over everything and shares its hits out; 1: each part on its own."""
    monkeypatch.setattr(rulecache, "WHOLE_RUN_SHARE", share)
    rulecache.clear()
    base = _same_answer(sample_snapshot)
    assert set(PLANTED) <= set(base["rule_id"])
    assert (rulecache.STATS["whole_runs"] > 0) == (share == 0.0), rulecache.STATS


def test_saved_rule_results_are_read_back_instead_of_worked_out(sample_snapshot, tmp_path):
    snap = sample_snapshot
    db = rstore.Store.open("sample")
    rulecache.clear()
    written = rulecache.save(snap, db, tmp_path)
    assert written > 0 and (tmp_path / rulecache.RESULTS_FILE).exists()
    rulecache.clear()
    assert rulecache.load(tmp_path) == written
    assert rulecache.load(tmp_path) == 0  # read once per version of the file
    base = _same_answer(snap)
    _same_answer(snap, planning.Plans.from_store(db))
    assert rulecache.STATS["worked_out"] == 0 and rulecache.STATS["whole_runs"] == 0, rulecache.STATS
    assert set(PLANTED) <= set(base["rule_id"])


def test_a_damaged_results_file_is_skipped(tmp_path):
    (tmp_path / rulecache.RESULTS_FILE).write_text('{"format": 1, "entries": {"zz": [', encoding="utf-8")
    assert rulecache.load(tmp_path) == 0  # the rules are then simply worked out


def test_the_code_digest_is_read_back_with_the_results(tmp_path, monkeypatch):
    """Reading the checks' syntax trees takes a good part of a second, so the results file keeps their digest
    for the exact source files it was made with."""
    want = rulecache._work_out_code()
    rulecache.write(tmp_path, {})
    monkeypatch.setattr(rulecache, "_CODE", None)  # as in a process that just started
    monkeypatch.setattr(rulecache, "_KNOWN_CODE", {})
    rulecache.load(tmp_path)
    monkeypatch.setattr(rulecache, "_work_out_code", lambda: pytest.fail("the code was read again"))
    assert rulecache._code() == want


def test_the_sample_rule_results_are_up_to_date(sample_snapshot):
    """data/sample/rule_results.json covers the demo's first page: the snapshot, and the seed store's plans as
    a planner and as everyone else sees them. After changing a rule, the catalog or the sample files, run
    .\\.venv\\Scripts\\python.exe -m roundup.sample_data --rule-results"""
    path = C.SAMPLE_DIR / rulecache.RESULTS_FILE
    payload = json.loads(path.read_text(encoding="utf-8"))
    rulecache.clear()
    rulecache.load(C.SAMPLE_DIR)
    plans = planning.Plans.from_store(rstore.Store.open("sample"))
    for p in (None, plans, plans.published_only()):
        _same_answer(sample_snapshot, p)  # whatever the file holds, the answers are the full run's
    if payload.get("made_with") != rulecache.made_with():
        pytest.skip(f"{path.name} was made with {payload.get('made_with')}; this computer has "
                    f"{rulecache.made_with()}, so its keys differ and the rules are worked out instead")
    assert rulecache.STATS["worked_out"] == 0 and rulecache.STATS["whole_runs"] == 0, (
        f"{path.name} is out of date: run .\\.venv\\Scripts\\python.exe -m roundup.sample_data --rule-results")


def test_the_snapshot_reads_the_saved_rule_results(sample_snapshot, monkeypatch):
    read: list[Path] = []
    monkeypatch.setattr(rulecache, "load", lambda folder: read.append(Path(folder)) or 0)
    data.load_snapshot("sample")
    assert read == [C.SAMPLE_DIR]


# ---------------------------------------------------------------------------
# Booking works out only its open tab
# ---------------------------------------------------------------------------
def _booking(monkeypatch, tmp_path, tab: str = ""):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "availability")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    if tab:
        at.session_state["booking_tab"] = tab
    return at.run()


def test_booking_works_out_only_the_open_tab(monkeypatch, tmp_path):
    from roundup.views import availability as page
    built: list[str] = []
    monkeypatch.setattr(page, "_plan", lambda *a, **k: built.append("group schedule") or (pd.DataFrame(),) * 4)
    monkeypatch.setattr(page, "_find", lambda *a, **k: built.append("open times") or pd.DataFrame())
    at = _booking(monkeypatch, tmp_path)  # "Build a group schedule" opens first
    assert not at.exception and built == ["group schedule"]
    built.clear()
    at.session_state["booking_tab"] = "Find a time"
    at.run()
    assert not at.exception and built == ["open times"]  # the group schedule isn't built
    # Both forms are still drawn, so what someone filled in on the other tab is kept.
    assert {"gb_name", "avail_size"} <= {w.key for w in [*at.text_input, *at.number_input]}


def test_booking_keeps_what_find_a_time_shows_after_a_visit_to_the_other_tab(monkeypatch, tmp_path):
    from roundup.views import availability as page
    monkeypatch.setattr(page, "_plan", lambda *a, **k: (pd.DataFrame(),) * 4)  # not what this test is about
    at = _booking(monkeypatch, tmp_path, tab="Find a time")
    assert not at.exception
    at.segmented_control(key="avail_show").set_value(["Blocked"]).run()
    for tab in ("Build a group schedule", "Find a time"):
        at.session_state["booking_tab"] = tab
        at.run()
    assert not at.exception and at.segmented_control(key="avail_show").value == ["Blocked"]


# ---------------------------------------------------------------------------
# Altair loads only when a chart is drawn
# ---------------------------------------------------------------------------
def test_pages_with_charts_load_altair_only_when_they_draw_one(tmp_path):
    env = {**os.environ, "DATA_MODE": "sample", "ROUNDUP_DATA_DIR": str(tmp_path), "SF_MODE": ""}
    code = "import sys; import roundup.views.resources, roundup.views.staff; print('altair' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=C.ROOT, env=env, capture_output=True, text=True,
                         timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "False"
