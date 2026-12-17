"""Speed without changing an answer: the store's fingerprint is worked out only after a write.
Invented data only (the sample store); nothing here reads data/raw/."""
from __future__ import annotations

from roundup import config as C
from roundup import store as rstore

from .conftest import WED

PM = "Program manager"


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
