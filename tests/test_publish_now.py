"""Assign and publish: covering a booking from "Who could cover" (Open needs) or the Assign pop-up puts it on
Home, the Calendar and the TV board in one click, while a draft still reaches no one until it's published.
Invented data only; the pages run in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import pytest

from roundup import config as C
from roundup import data, planning, store

from .test_pages import errors, run_page
from .test_todo import PM, _button, _store


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    yield
    store.reset_demo_store()  # the shared demo store: leave it as the next test expects it


def _cover_someone(at):
    """Open "Who could cover" on the first need someone is free for, and pick the first person offered."""
    covers = len([b for b in at.button if b.label == "Who could cover"])
    for i in range(covers):
        [b for b in at.button if b.label == "Who could cover"][i].click().run()
        assert errors(at) == []
        who = next((s for s in at.selectbox if str(s.key or "").endswith("-who")), None)
        if who is not None and who.options:
            # The list shows "Name · At work and free · ..."; the widget's value is the staff id.
            staff = data.load_snapshot("sample").staff
            ids = staff.loc[staff["name"] == who.options[0].split(" · ")[0], "staff_id"]
            who.set_value(ids.iloc[0]).run()
            assert errors(at) == []
            return who
    return None


@pytest.mark.parametrize("publish", [True, False], ids=["assign and publish", "save as a draft"])
def test_assign_and_publish_reaches_everyone_and_a_draft_reaches_no_one(monkeypatch, publish):
    at = run_page(monkeypatch, "needs", PM)
    at.selectbox(key="needs_dept").set_value("All programs").run()
    if _cover_someone(at) is None:
        pytest.skip("No need in the sample this week that someone is free for")
    go = _button(at, "-publish")
    if go is None:
        pytest.skip("The first person free has a conflict there: only a draft is offered")
    assert _button(at, "-add").label == "Save as a draft"
    db = _store(at)
    a_before, d_before = db.rows("assignments"), db.rows("duties")
    (go if publish else _button(at, "-add")).click().run()
    assert errors(at) == []
    a_after, d_after = db.rows("assignments"), db.rows("duties")
    if len(a_after) == len(a_before) + 1:  # a booking: a new assignment
        table, row = "assignments", a_after.iloc[-1]
    else:  # a duty planned in Roundup: the person goes on the duty itself
        both = d_after.merge(d_before, on="id", suffixes=("", "_old"))
        changed = both[both["staff_id"].astype(str) != both["staff_id_old"].astype(str)]
        assert len(changed) == 1
        table, row = "duties", changed.iloc[0]
    assert row["status"] == (store.PUBLISHED if publish else "draft")
    # What everyone else (and the TV board) sees: published plans only.
    seen = getattr(planning.Plans.from_store(db).published_only(), table)
    assert (int(row["id"]) in set(seen["id"].astype(int))) is publish
    assert (db.rows("audit_log")["action"].iloc[-1] == "published") is publish


def test_a_role_that_cannot_publish_only_ever_drafts(monkeypatch):
    # The store refuses a publish without the right, whatever the page shows.
    db = store.Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    a = db.add("assignments", PM, "Draft: someone on a lesson", event_id="e1", kind="staff", value="x",
               status="draft", created_by_role=PM)
    with pytest.raises(store.NotAllowed):
        db.publish("Staff member", "assignments", [a], "Published: someone on a lesson")
    assert db.get("assignments", a)["status"] == "draft"
