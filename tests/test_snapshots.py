"""Dated copies of the ski sheet and the ski bookings (roundup/snapshots.py), kept so the Audit can say what changed.

Every file here is written to pytest's own temporary folder, with invented rows; nothing is written to data/raw/.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import refresh, skischema, snapshots

TAKEN = datetime(2026, 12, 7, 7, 0)


def _sheet(**kw) -> pd.DataFrame:
    row = dict.fromkeys(skischema.SHEET_COLUMNS, "")
    row.update({"date": "2026-12-08", "half": "AM", "kind": "lesson", "title": "Ski lesson · Q.Z.",
                "instructor": "Wren Sample", "initials": "Q.Z.", "pkey": "s-0001", "resort": "DV"})
    row.update(kw)
    return pd.DataFrame([row])


@pytest.fixture(autouse=True)
def _never_real(monkeypatch):
    """Snapshots outside the sample's folder go through refresh.ensure_ignored first; tmp_path is outside the
    repository, so the real check passes it by. Record the calls so a test can say it was asked."""
    calls = []
    real = refresh.ensure_ignored

    def record(path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(refresh, "ensure_ignored", record)
    return calls


def test_a_snapshot_is_one_dated_file_with_taken_at_first_and_the_sources_columns_only(tmp_path):
    frame = _sheet(event_id="ski:0123456789abcdef", note_nobody_reads="x")
    path = snapshots.write("ski", frame, TAKEN, tmp_path)
    assert path == tmp_path / "snapshots" / "ski" / "20261207-070000.csv"
    written = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert list(written.columns) == [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS]  # never event_id or extras
    assert set(written[skischema.TAKEN_AT]) == {"2026-12-07T07:00:00"}
    assert written.loc[0, "pkey"] == "s-0001" and written.loc[0, "initials"] == "Q.Z."
    bookings = snapshots.write("ski_bookings", pd.DataFrame([{"booking_key": "b-1", "date": "2026-12-08",
                                                              "status": "Registered"}]), TAKEN, tmp_path)
    assert list(pd.read_csv(bookings).columns) == [skischema.TAKEN_AT, *skischema.BOOKING_COLUMNS]
    with pytest.raises(ValueError):
        snapshots.write("outlook", frame, TAKEN, tmp_path)  # only the ski sheet and the ski bookings are kept


def test_two_imports_in_one_second_keep_both(tmp_path):
    first = snapshots.write("ski", _sheet(), TAKEN, tmp_path)
    second = snapshots.write("ski", _sheet(instructor="Ash Sample"), TAKEN, tmp_path)
    assert first != second and first.exists() and second.exists()
    assert [f["instructor"].iloc[0] for _, f in snapshots.load("ski", tmp_path)] == ["Wren Sample", "Ash Sample"]


def test_load_goes_by_the_time_inside_each_file_oldest_first(tmp_path):
    """The sample's copies are named 1.csv and 2.csv (roundup/sampleshift.py): the time inside decides the order."""
    where = tmp_path / "snapshots" / "ski"
    where.mkdir(parents=True)
    later, earlier = TAKEN, TAKEN - timedelta(hours=6)
    _sheet(instructor="Later Sample").assign(**{skischema.TAKEN_AT: later.isoformat()}) \
        .loc[:, [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS]].to_csv(where / "1.csv", index=False)
    _sheet(instructor="Earlier Sample").assign(**{skischema.TAKEN_AT: earlier.isoformat()}) \
        .loc[:, [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS]].to_csv(where / "2.csv", index=False)
    loaded = snapshots.load("ski", tmp_path)
    assert [when for when, _ in loaded] == [earlier, later]
    assert [f["instructor"].iloc[0] for _, f in loaded] == ["Earlier Sample", "Later Sample"]
    assert all(list(f.columns) == [skischema.TAKEN_AT, *skischema.SHEET_COLUMNS] for _, f in loaded)
    assert snapshots.load("ski_bookings", tmp_path) == []  # none kept yet


def test_a_copy_from_before_a_column_existed_reads_it_as_blank(tmp_path):
    where = tmp_path / "snapshots" / "ski"
    where.mkdir(parents=True)
    old = _sheet()[["date", "half", "kind", "title", "instructor"]].assign(**{skischema.TAKEN_AT: TAKEN.isoformat()})
    old.to_csv(where / "20261207-070000.csv", index=False)
    [(when, frame)] = snapshots.load("ski", tmp_path)
    assert when == TAKEN and frame.loc[0, "pkey"] == "" and frame.loc[0, "below_grid"] == ""


def test_prune_removes_old_copies_by_the_time_in_their_names(tmp_path, monkeypatch):
    now = datetime(2027, 1, 20, 12, 0)
    old = snapshots.write("ski", _sheet(), now - timedelta(days=31), tmp_path)
    kept = snapshots.write("ski", _sheet(), now - timedelta(days=29), tmp_path)
    booking = snapshots.write("ski_bookings", pd.DataFrame([{"booking_key": "b-1"}]), now - timedelta(days=40),
                              tmp_path)
    named = tmp_path / "snapshots" / "ski" / "1.csv"  # a name that isn't a time: left alone
    named.write_text(f"{skischema.TAKEN_AT}\n{(now - timedelta(days=90)).isoformat()}\n", encoding="utf-8")
    assert snapshots.prune(tmp_path, now=now) == 2
    assert not old.exists() and not booking.exists() and kept.exists() and named.exists()
    # The default comes from config at call time.
    monkeypatch.setattr(C, "SNAPSHOT_KEEP_DAYS", 5)
    assert snapshots.prune(tmp_path, now=now) == 1 and not kept.exists()


def test_real_snapshots_are_written_only_where_git_ignores_them(tmp_path, monkeypatch, _never_real):
    snapshots.write("ski", _sheet(), TAKEN, tmp_path / "raw")
    assert len(_never_real) == 1  # checked first
    monkeypatch.setattr(C, "SAMPLE_DIR", tmp_path / "sample")
    snapshots.write("ski", _sheet(), TAKEN, tmp_path / "sample")
    assert len(_never_real) == 1  # the sample's own folder isn't real data


def test_git_ignores_the_real_snapshots_folder():
    probe = "data/raw/snapshots/x"
    try:
        res = subprocess.run(["git", "check-ignore", probe], cwd=C.ROOT, capture_output=True, text=True)
    except FileNotFoundError:  # git not on PATH: the same fallback refresh.ensure_ignored uses
        assert "data/raw/" in (C.ROOT / ".gitignore").read_text(encoding="utf-8")
        return
    assert res.returncode == 0 and res.stdout.strip() == probe
