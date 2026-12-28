"""Speed without changing an answer: the store's fingerprint is worked out only after a write, the rules only
for the days, weeks and resources that changed (roundup/rulecache.py), Booking only for its open tab, and
Altair only when a chart is drawn. Invented data only (the sample files and store); nothing here reads
data/raw/."""
from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import os
import re
import shutil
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
# What tests/test_rules.py expects the sample to plant (test_sample_snapshot_has_planted_violations,
# test_sample_plants_each_department_check and test_the_sample_plants_a_room_closure).
PLANTED = ("double_booked_program", "bike_sharing", "program_vs_session", "block_capacity", "time_blocks",
           "weekdays_only", "oc_groups_by_request", "staff_double_booked", "weekly_hours", "days_off",
           "specialist_hours", "vehicle_double_booked", "room_double_booked", "arena_horse_limit", "equipment_pool",
           "lodge_turnover", "two_departments", "volunteer_unfilled", "room_closed")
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
    (tmp_path / rulecache.RESULTS_FILE).write_text('{"format": 2, "entries": {"zz": [', encoding="utf-8")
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
    plans = planning.Plans.from_store(rstore.Store.open("sample", seed=C.SAMPLE_DIR / rstore.SEED_FILE))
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


def _move_dates(text: str, days: int) -> str:
    """Every ISO date in a file's text moved by `days`, as roundup/sampleshift.py (on main) moves the sample."""
    return re.sub(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)",
                  lambda m: (date(int(m[1]), int(m[2]), int(m[3])) + timedelta(days=days)).isoformat(), text)


def _sample_copy(dest: Path, days: int = 0) -> Path:
    """data/sample/ copied without its rule results, every date in it moved by `days` (invented data only)."""
    shutil.copytree(C.SAMPLE_DIR, dest, ignore=shutil.ignore_patterns(rulecache.RESULTS_FILE))
    if days:
        for path in dest.rglob("*"):
            if path.is_file():
                path.write_text(_move_dates(path.read_text(encoding="utf-8"), days), encoding="utf-8")
    return dest


def test_the_sample_rule_results_are_made_from_data_sample_itself(monkeypatch):
    """Named outright, never left to defaults: on main, sample mode's default folder and store seed are a world
    tiled from data/sample/'s two weeks around today (roundup/sampleshift.py). Results made from that world would
    never match the sample the tests use, and every later week would list their hits on the wrong days."""
    from roundup import sample_data
    asked: dict = {}
    load, opened = data.load_snapshot, rstore.Store.open

    def snapshot(mode=None, folder=None):
        asked["folder"] = folder
        return load(mode) if folder is None else load(mode, folder=folder)

    def store(cls, mode, folder=None, seed=None):
        asked["seed"] = seed
        return opened(mode, folder, seed)

    monkeypatch.setattr(data, "load_snapshot", snapshot)
    monkeypatch.setattr(rstore.Store, "open", classmethod(store))
    # Nothing is written to data/sample/ here: only what the results would be made from is noted.
    monkeypatch.setattr(rulecache, "save", lambda snap, db, folder: asked.update(made_from=snap.folder,
                                                                                 to=Path(folder)) or 0)
    sample_data.save_rule_results()
    assert asked == {"folder": C.SAMPLE_DIR, "seed": C.SAMPLE_DIR / rstore.SEED_FILE, "made_from": C.SAMPLE_DIR,
                     "to": C.SAMPLE_DIR}


def _read_sample_from(monkeypatch, folder: Path) -> None:
    monkeypatch.setattr(C, "SAMPLE_DIR", folder)
    monkeypatch.setattr(C, "SF_SAMPLE_DIR", folder / "salesforce")


@pytest.mark.parametrize("rows_moved", [False, True], ids=["read with the rows it was made from",
                                                            "read with the rows moved too"])
def test_a_results_file_whose_dates_were_moved_is_never_used(sample_snapshot, tmp_path, monkeypatch, rows_moved):
    """roundup/sampleshift.py (on main) copies every sample file with its dates moved by whole weeks, the rule
    results too. That moves each hit's day but not its key (a hex digest). Read with the rows the keys were made
    from, every hit would be listed a week late; read with the moved rows, the keys simply don't match. Either
    way the file's entries no longer match their digest, so a moved copy is never used."""
    made = tmp_path / "made"
    made.mkdir()
    rulecache.clear()
    rulecache.save(sample_snapshot, rstore.Store.open("sample"), made)  # from data/sample/, as sample_data does
    text = (made / rulecache.RESULTS_FILE).read_text(encoding="utf-8")
    moved = _move_dates(text, 7)
    assert moved != text
    folder = _sample_copy(tmp_path / "sample", days=7 if rows_moved else 0)
    (folder / rulecache.RESULTS_FILE).write_text(moved, encoding="utf-8")
    rulecache.clear()
    assert rulecache.load(folder) == 0
    _read_sample_from(monkeypatch, folder)
    rulecache.clear()
    snap = data.load_snapshot("sample")
    assert (snap.window != sample_snapshot.window) == rows_moved
    _same_answer(snap)  # every hit on its own day
    _same_answer(snap, planning.Plans.from_store(rstore.Store.open("sample")))


def test_rule_results_written_after_the_snapshot_was_read_are_still_used(sample_snapshot, tmp_path, monkeypatch):
    """/refresh-data writes the CSVs first and the rule results last. A page that reads the new snapshot in
    between (the TV board reloads every few seconds) finds the results file as it was then. The new one is read
    when it lands, the next time a part isn't kept, without reading the snapshot again."""
    made = tmp_path / "made"
    made.mkdir()
    rulecache.clear()
    rulecache.save(sample_snapshot, rstore.Store.open("sample"), made)  # what the refresh writes last
    folder = _sample_copy(tmp_path / "sample")
    old = folder / rulecache.RESULTS_FILE
    old.write_text('{"format": 0, "entries": {}}\n', encoding="utf-8")  # the last refresh's, in a format gone by
    _read_sample_from(monkeypatch, folder)
    rulecache.clear()  # a page process that has worked nothing out yet
    snap = data.load_snapshot("sample")  # read before the refresh's results land
    shutil.copyfile(made / rulecache.RESULTS_FILE, old)  # they land
    later = old.stat().st_mtime + 60
    os.utime(old, (later, later))
    db = rstore.Store.open("sample")
    _reset_stats()
    _same_answer(snap)
    _same_answer(snap, planning.Plans.from_store(db))
    _same_answer(snap, planning.Plans.from_store(db).published_only())
    assert rulecache.STATS["worked_out"] == 0 and rulecache.STATS["whole_runs"] == 0, rulecache.STATS


def test_the_results_file_pairs_the_code_digest_with_the_sources_it_came_from(tmp_path, monkeypatch):
    """If Roundup's files change on disk while a refresh runs (a pull or a merge), the results file still names
    the sources the code digest was worked out from, so a process with the new code never trusts old parts."""
    monkeypatch.setattr(rulecache, "_CODE", None)
    check, _, _ = rulecache._code()
    sources = rulecache._sources()
    monkeypatch.setattr(rulecache, "_sources", lambda: "changed on disk since")
    rulecache.write(tmp_path, {})
    code = json.loads((tmp_path / rulecache.RESULTS_FILE).read_text(encoding="utf-8"))["code"]
    assert list(code) == [sources] and code[sources][0] == check.hex()


# ---------------------------------------------------------------------------
# What the keys cover, and checks looked up by name
# ---------------------------------------------------------------------------
def _is_module(name: str) -> bool:
    try:
        importlib.import_module(name)
    except ImportError:
        return False
    return True


def _reached_elsewhere(module, roots) -> set[tuple[str | None, str]]:
    """What the code reachable from `roots` in `module` (as rulecache._reachable walks it) takes from another
    Roundup module: (the name it is used by, "roundup.module.name")."""
    tree = ast.parse(inspect.getsource(module))
    named: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            named[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                named.update({n.id: node for n in ast.walk(t) if isinstance(n, ast.Name)})
    imported: dict[str, tuple[bool, str]] = {}  # name -> (a module?, full name)
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level:
            base = importlib.util.resolve_name("." * n.level + (n.module or ""), module.__package__)
            for a in n.names:
                imported[a.asname or a.name] = (_is_module(f"{base}.{a.name}"), f"{base}.{a.name}")
    seen, todo = set(), list(roots)
    while todo:
        name = todo.pop()
        if name in seen or name not in named:
            continue
        seen.add(name)
        todo += [n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(named[name])
                 if isinstance(n, (ast.Name, ast.Attribute))]
    used = set()
    for name in seen:
        for n in ast.walk(named[name]):
            if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                    and imported.get(n.value.id, (False,))[0]):
                used.add((n.value.id, f"{imported[n.value.id][1]}.{n.attr}"))
            elif isinstance(n, ast.Name) and n.id in imported and not imported[n.id][0]:
                used.add((None, imported[n.id][1]))
    return used


def test_kept_checks_reach_only_code_their_keys_cover():
    """A check whose hits are kept (split by day, week or resource) is keyed on its own code in rules.py, the plan
    functions in rulecache.PLAN_FUNCTIONS, the whole rules catalog module, and the constants that code reads
    (Module.UPPERCASE). If it called anything else in another Roundup module, or read a lowercase setting,
    saved results could outlive a change there: this fails first. ("Whole" checks run every time.)"""
    kept = [c.name for c in rules.CHECKS if c.split != "whole"]
    used = _reached_elsewhere(rules, kept + list(rulecache.RULE_HELPERS))
    used |= _reached_elsewhere(planning, list(rulecache.PLAN_FUNCTIONS))
    covered = {f"roundup.planning.{f}" for f in rulecache.PLAN_FUNCTIONS}
    loose = []
    for alias, full in sorted(used, key=lambda u: u[1]):
        module, _, attr = full.rpartition(".")
        if module == "roundup.catalog" or full in covered:
            continue
        if alias and attr.isupper() and rulecache._constants({(alias, attr)}) != rulecache._constants(set()):
            continue  # a constant: its value is part of every key
        loose.append(full)
    assert not loose, (f"Kept checks use {loose}, which their keys don't cover: add it to rulecache's code "
                       f"digest, or make the check \"whole\" in rules.CHECKS")
    assert any(full.startswith("roundup.config.") for _, full in used)  # the walk does see other modules


def test_a_check_replaced_while_running_is_what_runs(sample_snapshot, monkeypatch):
    """rules.CHECKS names each check, and each run looks it up by that name, so a stand-in put in its place (as a
    test may do) is what runs: never the real one, nor the hits kept from it."""
    snap = sample_snapshot
    rulecache.clear()
    with catalog.using({}):
        kept = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window, today=TODAY)
    assert "bike_sharing" in set(kept["rule_id"])
    monkeypatch.setattr(rules, "check_bike_sharing", lambda events: [])
    for enabled in (True, False):
        monkeypatch.setattr(rulecache, "ENABLED", enabled)
        with catalog.using({}):
            found = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window, today=TODAY)
        assert "bike_sharing" not in set(found["rule_id"]), enabled
        assert {"double_booked_program", "staff_double_booked"} <= set(found["rule_id"])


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
    at = _booking(monkeypatch, tmp_path)  # "Find a time" opens first
    assert not at.exception and built == ["open times"]
    built.clear()
    at.session_state["booking_tab"] = "Build a group schedule"
    at.run()
    assert not at.exception and built == ["group schedule"]  # the open times aren't worked out
    # Both forms are still drawn, so what someone filled in on the other tab is kept.
    assert {"gb_name", "avail_size"} <= {w.key for w in [*at.text_input, *at.number_input]}


def test_booking_keeps_what_find_a_time_shows_after_a_visit_to_the_other_tab(monkeypatch, tmp_path):
    from roundup.views import availability as page
    monkeypatch.setattr(page, "_plan", lambda *a, **k: (pd.DataFrame(),) * 4)  # not what this test is about
    at = _booking(monkeypatch, tmp_path, tab="Find a time")
    assert not at.exception
    # The grid (Wave 20): a time block picked stays picked after a visit to the other tab.
    cell = next(b for b in at.button if str(b.key or "").startswith("bkc_open"))
    cell.click().run()
    for tab in ("Build a group schedule", "Find a time"):
        at.session_state["booking_tab"] = tab
        at.run()
    assert not at.exception and [b for b in at.button if str(b.key or "").startswith("bkc_open_on_")]


def test_requirements_ask_for_a_streamlit_whose_tabs_say_which_is_open():
    """Booking gives st.tabs a key and on_change="rerun" (Streamlit 1.55) and reads each tab's .open, which works
    out only the open tab reliably from 1.59: an older Streamlit would fail on Booking."""
    floor = re.search(r"^streamlit>=([\d.]+)", (C.ROOT / "requirements.txt").read_text(encoding="utf-8"), re.M)
    assert floor and tuple(int(x) for x in floor[1].split(".")) >= (1, 59), floor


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
