"""The demo's sample follows today (roundup/sampleshift.py): sample mode reads a copy of data/sample/ moved
forward by whole weeks, so today falls in the anchor's week. Every test pins today and builds its copies
under a temporary folder; the committed sample is never changed. Invented data only."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, planning, rules, sample_store, sampleshift, store
from roundup.salesforce import settings as sf_settings
from roundup.sources import metabase
from roundup.store import Store

# A Wednesday 13 weeks after the anchor (Mon Dec 7, 2026). The moved copy runs Mar 1 to Apr 5, 2027, across
# the change to daylight saving time on Sun Mar 14, 2027.
FAR = date(2027, 3, 10)
SHIFT = 91


@pytest.fixture(scope="module")
def moved(tmp_path_factory):
    """The sample moved to follow a pinned today far ahead, built once for this file."""
    root = tmp_path_factory.mktemp("copies")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
        mp.setattr(data, "mountain_now", lambda: datetime.combine(FAR, time(9)))
        mp.setattr(data, "mountain_today", lambda: FAR)
        where = sampleshift.folder(FAR, root=root)
        seed = sampleshift.seed_file(FAR, root=root)
        yield SimpleNamespace(root=root, folder=where, seed=seed,
                              snap=data.load_snapshot("sample", folder=where))


def _day(value) -> date:
    return pd.Timestamp(value).date()


# ---------------------------------------------------------------------------
# How far, and the dates in a file's text
# ---------------------------------------------------------------------------
def test_weeks_ahead_puts_today_on_its_own_weekday_in_the_anchors_week():
    anchor = C.SAMPLE_ANCHOR_DATE
    assert sampleshift.weeks_ahead(anchor) == 0
    assert sampleshift.weeks_ahead(anchor + timedelta(days=6)) == 0
    assert sampleshift.weeks_ahead(anchor + timedelta(days=7)) == 1
    assert sampleshift.weeks_ahead(FAR) == SHIFT // 7
    assert sampleshift.weeks_ahead(anchor - timedelta(days=30)) == 0  # never back before the anchor
    for today in (date(2027, 1, 5), FAR, date(2027, 7, 4), date(2028, 2, 29)):
        start = anchor + timedelta(weeks=sampleshift.weeks_ahead(today))
        assert start.weekday() == 0 and start <= today < start + timedelta(days=7)


@pytest.mark.parametrize("before, days, after", [
    ("2026-12-08", 7, "2026-12-15"),
    ("2026-12-08T15:00:00", 7, "2026-12-15T15:00:00"),                    # naive: Utah wall time
    ("2026-12-08 15:00", 7, "2026-12-15 15:00"),
    ("2026-11-30T00:00:00Z", SHIFT, "2027-03-01T00:00:00Z"),              # a Salesforce date field
    # Instants keep their Utah wall time across daylight saving time: 2:45 PM stays 2:45 PM.
    ("2026-12-08T21:45:00.000+0000", 98, "2027-03-16T20:45:00.000+0000"),
    ("2026-12-09T12:00:00Z", 98, "2027-03-17T11:00:00Z"),
    ("2026-12-07T07:00-07:00", 98, "2027-03-15T07:00-06:00"),             # Utah's offset on the new date
    ("2027-03-10T00:00:00.000Z", 7, "2027-03-16T23:00:00.000Z"),         # a fraction: an instant (5 PM)
    ("2026-10-27T15:00:00.25+00:00", 7, "2026-11-03T16:00:00.25+00:00"),  # back to standard time
    ("2026-12-08T10:00:00-05:00", 7, "2026-12-15T10:00:00-05:00"),        # another zone keeps its offset
    ("Week of Dec 07", SHIFT, "Week of Mar 08"),                          # Equestrian sheet tabs
    ("Week of Dec 28", 7, "Week of Jan 04"),
    ("Week of Jan 04", 7, "Week of Jan 11"),
    ("Week of Dec 7", SHIFT, "Week of Mar 8"),
    ("x,SAMPLE00001,Winter Session 1 (6 Weeks),2026-11-30T00:00:00,2027-01-04T00:00:00,True", 7,
     "x,SAMPLE00001,Winter Session 1 (6 Weeks),2026-12-07T00:00:00,2027-01-11T00:00:00,True"),
])
def test_shift_text_moves_every_kind_of_date(before, days, after):
    assert sampleshift.shift_text(before, days, C.SAMPLE_ANCHOR_DATE) == after


def test_shift_text_leaves_everything_else_alone():
    text = ('Appt-900001,a1WS00000000000001,"09:00:00.000Z",Room 101,2026-13-45,12026-12-081,Week of Dex 07,'
            "10:30am,Monoski")
    assert sampleshift.shift_text(text, 14) == text
    assert sampleshift.shift_text("2026-12-08T09:00:00Z", 0) == "2026-12-08T09:00:00Z"


# ---------------------------------------------------------------------------
# The moved copy
# ---------------------------------------------------------------------------
def test_the_moved_window_covers_today_and_keeps_every_event(moved, sample_snapshot):
    assert moved.folder.parent == moved.root / sampleshift.COPIES and moved.folder.name.endswith("-w13")
    first, last = (date.fromisoformat(d) for d in moved.snap.window)
    assert first <= FAR <= last
    assert (first, last) == tuple(date.fromisoformat(d) + timedelta(days=SHIFT) for d in sample_snapshot.window)
    assert len(moved.snap.events) == len(sample_snapshot.events)
    # Every event at the same wall time, whole weeks later (instants included, across daylight saving time).
    shifted = (sample_snapshot.events["start"] + pd.Timedelta(days=SHIFT)).sort_values().tolist()
    assert moved.snap.events["start"].sort_values().tolist() == shifted
    assert data.app_today(moved.snap.events, "sample", moved.snap.window) == FAR
    # The committed sample is untouched.
    committed = (C.SAMPLE_DIR / "refreshed_at.txt").read_text(encoding="utf-8")
    assert f"window_start={sample_snapshot.window[0]}" in committed


def test_every_planted_rule_hit_moves_by_the_same_whole_weeks(moved, sample_snapshot):
    def hits(s, shift=0):
        found = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
        return sorted((r, sev, _day(d) + timedelta(days=shift))
                      for r, sev, d in zip(found["rule_id"], found["severity"], found["date"]))

    before = hits(sample_snapshot, SHIFT)
    assert before and hits(moved.snap) == before


def test_the_moved_seed_fits_the_moved_snapshot(moved):
    seed = json.loads(moved.seed.read_text(encoding="utf-8"))
    ids = {r["event_id"] for rows in seed.values() for r in rows if isinstance(r, dict) and r.get("event_id")}
    assert ids and ids <= set(moved.snap.events["event_id"])
    week = C.SAMPLE_ANCHOR_DATE + timedelta(days=SHIFT + 7)  # the planted week, moved
    assert {r["day"] for r in seed["duties"]} <= {str(week + timedelta(days=i)) for i in range(5)}
    assert {r["source_as_of"] for r in seed["change_requests"]} == {f"{week - timedelta(days=7)}T07:00"}
    db, committed = Store.open("sample", seed=moved.seed), Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)
    assert {t: len(db.rows(t)) for t in store.TABLES} == {t: len(committed.rows(t)) for t in store.TABLES}
    # The same three planted conflicts as the committed demo (tests/test_store.py).
    s = moved.snap
    plans = planning.Plans.from_store(db)
    merged = planning.merge(s.events, plans, s.staff)
    found = rules.run_all_checks(merged, s.staff, planning.resources_with(s.resources, merged, plans), s.window,
                                 plans=plans)
    base = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    new = found[~found["key"].isin(set(base["key"])) & (found["severity"] == "conflict")]
    assert sorted(new["rule_id"]) == ["horse_unavailable", "on_time_off", "vehicle_double_booked"]


def test_the_moved_copy_has_its_own_rule_results_and_they_give_a_full_runs_answer(moved, monkeypatch):
    """Built with the seed, from the moved files (the committed rule_results.json is never copied: moved, its
    hits would sit on days their keys weren't made for). Read back in a fresh process, they answer as every
    check over the whole schedule does, with nothing worked out again."""
    from roundup import catalog, rulecache
    assert (moved.folder / rulecache.RESULTS_FILE).exists()
    rulecache.clear()  # as in a process that just started: only the file
    assert rulecache.load(moved.folder) > 0  # a moved copy of the committed file would be refused (0)
    s = moved.snap
    plans = planning.Plans.from_store(Store.open("sample", seed=moved.seed))

    def full_run(*args, plans=None):
        with monkeypatch.context() as mp:
            mp.setattr(rulecache, "ENABLED", False)
            return rules.run_all_checks(*args, plans=plans, today=FAR)

    for p in (None, plans, plans.published_only()):
        if p is None:
            args = (s.events, s.staff, s.resources, s.window)
            with catalog.using({}):  # as the first page and rulecache.save run it
                got, want = rules.run_all_checks(*args, today=FAR), full_run(*args)
        else:
            merged = planning.merge(s.events, p, s.staff)
            args = (merged, s.staff, planning.resources_with(s.resources, merged, p), s.window)
            got, want = rules.run_all_checks(*args, plans=p, today=FAR), full_run(*args, plans=p)
        pd.testing.assert_frame_equal(got, want, check_exact=True)
    assert rulecache.STATS["worked_out"] == 0 and rulecache.STATS["whole_runs"] == 0, rulecache.STATS
    assert rulecache.STATS["fallbacks"] == 0 and rulecache.STATS["reused"] > 0


def test_a_failure_saving_the_moved_rule_results_never_stops_the_seed(moved, monkeypatch, tmp_path):
    from roundup import rulecache
    copy = tmp_path / "copy"
    copy.mkdir()
    for src in moved.folder.rglob("*"):
        if src.is_file() and src.name not in (store.SEED_FILE, rulecache.RESULTS_FILE):
            (copy / src.relative_to(moved.folder)).parent.mkdir(parents=True, exist_ok=True)
            (copy / src.relative_to(moved.folder)).write_bytes(src.read_bytes())
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: copy)

    def broken(*a, **k):
        raise OSError("invented failure: the disk is full")

    monkeypatch.setattr(rulecache, "save", broken)
    seed = sampleshift.seed_file(FAR)
    assert seed == copy / store.SEED_FILE and seed.read_bytes() == moved.seed.read_bytes()
    assert not (copy / rulecache.RESULTS_FILE).exists()  # the rules are then simply worked out


def test_the_copy_is_built_once_and_reused(moved, monkeypatch):
    monkeypatch.setattr(sampleshift, "_build", lambda *a: pytest.fail("built the copy again"))
    assert sampleshift.folder(FAR, root=moved.root) == moved.folder
    assert sampleshift.folder(FAR + timedelta(days=4), root=moved.root) == moved.folder  # same week, Sunday
    assert sampleshift.seed_file(FAR, root=moved.root) == moved.seed
    assert not [p for p in moved.folder.parent.iterdir() if ".tmp" in p.name]


def test_copies_older_than_eight_days_are_tidied_away(tmp_path):
    now = datetime.combine(FAR, time(9)).timestamp()
    base = tmp_path / sampleshift.COPIES
    ages = {"old-w12": 9, "half-built-w12.tmp-1-2": 20, "recent-w12": 1, "new-w13": 30}
    for name, days in ages.items():
        (base / name).mkdir(parents=True)
        os.utime(base / name, (now - days * 86400, now - days * 86400))
    sampleshift._tidy(base, keep=base / "new-w13", now=now)
    assert sorted(p.name for p in base.iterdir()) == ["new-w13", "recent-w12"]


def test_sample_mode_reads_the_moved_copy_everywhere(moved, monkeypatch):
    monkeypatch.setattr(sampleshift, "folder", lambda today=None, root=None: moved.folder)
    monkeypatch.setattr(C, "SF_MODE", "")
    assert data.load_snapshot("sample").folder == moved.folder
    reader, _ = sf_settings.get_reader("sample", moved.folder)
    assert reader.folder == moved.folder / "salesforce"
    days = {_day(r["Start_Date__c"]) for r in reader.offerings()}
    assert min(days) == date.fromisoformat(moved.snap.window[0])
    history, committed = data.load_group_history("sample"), metabase.load_group_history(C.SAMPLE_DIR)
    assert len(history) == len(committed) > 0
    assert [_day(d) for d in history["date"]] == [_day(d) + timedelta(days=SHIFT) for d in committed["date"]]
    assert sampleshift.seed_file(FAR) == moved.seed  # Store.open("sample")'s default seed
    # Salesforce sample records asked for in real mode stay the committed ones.
    monkeypatch.setattr(C, "SF_MODE", "sample")
    assert sf_settings.get_reader("real", C.RAW_DIR)[0].folder == C.SF_SAMPLE_DIR


def test_without_the_setting_or_in_the_anchors_week_it_is_the_committed_sample(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", False)
    assert sampleshift.folder(FAR, root=tmp_path) == C.SAMPLE_DIR
    assert sampleshift.seed_file(FAR, root=tmp_path) == C.SAMPLE_DIR / store.SEED_FILE
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    in_week = C.SAMPLE_ANCHOR_DATE + timedelta(days=5)
    assert sampleshift.folder(in_week, root=tmp_path) == C.SAMPLE_DIR
    assert sampleshift.seed_file(in_week, root=tmp_path) == C.SAMPLE_DIR / store.SEED_FILE
    assert not (tmp_path / sampleshift.COPIES).exists()


def test_the_snapshot_stamp_changes_the_monday_the_sample_moves(monkeypatch):
    # Pages that cache by the stamp alone must not keep last week's copy on a server that runs across a Monday.
    monkeypatch.setattr(C, "SF_MODE", "")

    def stamps(follows: bool) -> list[float]:
        monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", follows)
        out = []
        for day in (date(2026, 12, 20), date(2026, 12, 21)):  # a Sunday, then the Monday after it
            monkeypatch.setattr(data, "mountain_today", lambda day=day: day)
            out.append(data.snapshot_stamp("sample"))
        return out

    sunday, monday = stamps(True)
    assert sunday != monday
    assert len(set(stamps(False))) == 1  # the sample on its own dates: only new files change it


def test_the_default_week_builds_exactly_the_committed_seed(sample_snapshot):
    s = sample_snapshot
    built = sample_store.build_seed(s.events, s.staff, s.window)
    committed = json.loads((C.SAMPLE_DIR / store.SEED_FILE).read_text(encoding="utf-8"))
    assert json.loads(json.dumps(built, default=str)) == committed
