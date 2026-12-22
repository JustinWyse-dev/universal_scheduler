"""The sample on Utah's real clock (sampleshift.as_of_today, data.load_snapshot and data.source_times): in sample
mode the sample is Roundup's own database, current as of the start of each day. Every source is as of midnight
today, and a source is out of date by the same rule as real data's. These tests pin Utah's clock and read the
committed sample in place (following today off, as tests/conftest.py sets it). Invented data only."""
from __future__ import annotations

import shutil
from datetime import date, datetime

import pytest

from roundup import config as C
from roundup import data, sampleshift
from roundup.salesforce import settings as sf_settings

from .test_pages import errors, run_page

WED = datetime(2026, 12, 16, 10, 0)  # Wed Dec 16, 2026, 10:00 AM in Utah: inside the committed sample's weeks
MIDNIGHT = "2026-12-16T00:00-07:00"


def _pin(monkeypatch, now: datetime) -> None:
    monkeypatch.setattr(data, "mountain_now", lambda: now)
    monkeypatch.setattr(data, "mountain_today", lambda: now.date())


@pytest.fixture
def wed(monkeypatch):
    """The committed sample, read in place on Wed Dec 16, 2026 at 10:00 AM (Utah time)."""
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", False)
    monkeypatch.setattr(C, "SF_MODE", "")
    _pin(monkeypatch, WED)
    return data.load_snapshot("sample")


def test_as_of_today_is_midnight_in_utah_with_that_dates_offset():
    assert sampleshift.as_of_today(date(2026, 12, 16)) == MIDNIGHT
    summer = sampleshift.as_of_today(date(2027, 3, 15))  # daylight saving time from Sun Mar 14, 2027
    assert summer.startswith("2027-03-15T00:00") and summer.endswith("-06:00")
    assert sampleshift.as_of_today(datetime(2026, 12, 16, 23, 59)) == MIDNIGHT


def test_the_sample_is_as_of_midnight_today_every_source_alike(wed):
    assert wed.refreshed_at.startswith("2026-12-16T00:00") and wed.refreshed_at == MIDNIGHT
    assert wed.salesforce and all(s.as_of == wed.refreshed_at for s in wed.salesforce.values())
    assert wed.ski_bookings_as_of == wed.refreshed_at  # the ski bookings' daily log too
    assert wed.window == ("2026-11-30", "2027-01-04")  # where the copy starts and stops is still the file's
    times = data.source_times(wed, now=WED)
    assert {s.as_of for s in times if s.as_of} == {MIDNIGHT}
    # The committed files are untouched: they still say when the sample was made.
    assert "refreshed_at=2026-12-07T07:00-07:00" in (C.SAMPLE_DIR / "refreshed_at.txt").read_text(encoding="utf-8")


def test_a_sample_source_is_out_of_date_by_utahs_clock_as_real_data_is(wed):
    assert not [s.key for s in data.source_times(wed, now=WED) if s.stale]
    assert not [s.key for s in data.source_times(wed) if s.stale]  # Utah's clock (pinned here) by default
    later = {s.key: s for s in data.source_times(wed, now=datetime(2026, 12, 17, 7, 0))}  # 31 hours on
    assert later["outlook"].stale and later["sf:offerings"].stale and later["ski_bookings"].stale
    assert later["ski"].stale and later["equestrian"].stale
    # Documents kept by hand never are (their age says nothing), in either mode.
    assert not later["school"].stale and not later["ski_coverage"].stale and not later["ski_checkoffs"].stale


def test_salesforce_sample_records_take_the_samples_as_of_in_sample_mode_only(monkeypatch):
    reader, _ = sf_settings.get_reader("sample", C.SAMPLE_DIR, MIDNIGHT)
    assert reader.offerings() and reader.status()["offerings"].as_of == MIDNIGHT
    unset, _ = sf_settings.get_reader("sample", C.SAMPLE_DIR)  # no "as of" given: each fixture's own
    assert unset.offerings() and unset.status()["offerings"].as_of == "2026-12-07T07:00-07:00"
    # Asked for with real data (SF_MODE = sample), the committed records keep their own "as of".
    monkeypatch.setattr(C, "SF_MODE", "sample")
    real, _ = sf_settings.get_reader("real", C.RAW_DIR, MIDNIGHT)
    assert real.offerings() and real.status()["offerings"].as_of == "2026-12-07T07:00-07:00"


def test_a_world_and_a_copy_of_the_sample_keep_their_own_as_of(tmp_path, monkeypatch):
    """Only the committed sample read in place is moved to midnight today: a world is built for its own day and
    says so in its files, and any other folder of sample files says what its files say."""
    _pin(monkeypatch, WED)
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
    world = sampleshift.folder(date(2026, 12, 18), root=tmp_path / "worlds")  # a Friday's world, read on Wednesday
    snap = data.load_snapshot("sample", folder=world)
    assert snap.refreshed_at == "2026-12-18T00:00-07:00" == snap.ski_bookings_as_of
    assert {s.as_of for s in snap.salesforce.values()} == {"2026-12-18T00:00-07:00"}
    copy = tmp_path / "copy"
    shutil.copytree(C.SAMPLE_DIR, copy)
    snap = data.load_snapshot("sample", folder=copy)
    assert snap.refreshed_at == "2026-12-07T07:00-07:00" == snap.ski_bookings_as_of
    assert {s.as_of for s in snap.salesforce.values()} == {"2026-12-07T07:00-07:00"}


def test_the_header_says_the_data_is_as_of_midnight_today(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    _pin(monkeypatch, WED)
    at = run_page(monkeypatch, "home", "Program manager")
    assert errors(at) == []
    text = " ".join(m.value for m in at.markdown).replace("\xa0", " ").replace("\u2060", "")
    assert "Data as of Wed Dec 16, 12:00 AM" in text
    assert "Some data may be out of date" not in text
