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


def _sample_id(label: str) -> str:
    """The staff id behind a Person choice ("Name · At work and free · ...")."""
    staff = data.load_snapshot("sample").staff
    return str(staff.loc[staff["name"] == label.split(" · ")[0], "staff_id"].iloc[0])


def _duty_as_seen(db, by_planners: bool):
    """Duty 4 (the sample's published barn chores on Thu Dec 17) as people who plan see it, or as everyone else
    and the TV board see it (published plans only)."""
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(db)
    merged = planning.merge(snap.events, plans if by_planners else plans.published_only(), snap.staff)
    return merged.set_index("event_id").loc["duty-4"]


def test_a_draft_change_to_a_published_duty_never_takes_it_out_of_sight(monkeypatch):
    """"Save as a draft" on a duty that is already published used to set the duty itself back to draft, so it
    dropped off staff's and volunteers' pages and the TV board until someone published it again. Now the duty
    stays as published and the change waits beside it, seen only by people who plan; a second draft takes the
    first one's place; publishing the change makes it the duty's own."""
    from types import SimpleNamespace

    from roundup.views import assign
    at = run_page(monkeypatch, "assign", PM, {"event": "duty-4"})
    assert errors(at) == []
    db = _store(at)
    was = db.get("duties", 4)
    assert was["status"] == store.PUBLISHED and was["staff_id"]
    picks = [_sample_id(o) for o in at.selectbox(key="dlg-duty-4-who").options]
    assert len(picks) >= 2
    for sid in picks[:2]:  # a draft, then another draft for the same duty
        # After a save the pop-up holds only its done line (cp3a #31): open it again for the next pick.
        if "_rb_assign" not in at.session_state or not [s for s in at.selectbox if s.key == "dlg-duty-4-who"]:
            at = run_page(monkeypatch, "assign", PM, {"event": "duty-4"})
        at.selectbox(key="dlg-duty-4-who").set_value(sid).run()
        _button(at, "dlg-duty-4-add").click().run()  # Save as a draft (Add as a draft anyway, with a conflict)
        assert errors(at) == []
        duty = db.get("duties", 4)
        assert (duty["status"], duty["staff_id"]) == (store.PUBLISHED, was["staff_id"])  # unchanged for everyone
        seen = _duty_as_seen(db, by_planners=False)
        assert list(seen["staff"]) == [was["staff_id"]] and not planning.is_draft(seen)
        planned = _duty_as_seen(db, by_planners=True)
        assert list(planned["staff"]) == [sid] and planning.is_draft(planned)
    pending = db.rows("assignments")
    pending = pending[(pending["event_id"] == "duty-4") & (pending["status"] == "draft")]
    assert list(pending["value"]) == [picks[1]]  # one change waiting, the latest
    # The Duties tab still says who is on it as published, and names the change waiting.
    staff = data.load_snapshot("sample").staff
    names = dict(zip(staff["staff_id"], staff["name"]))
    table = assign._duty_table(SimpleNamespace(plans=planning.Plans.from_store(db), staff_name=names.get),
                               db.rows("duties", id=4))
    assert table.iloc[0]["Who"] == names[was["staff_id"]]
    assert table.iloc[0]["Status"] == f"✔︎ Published · ✎ draft change to {names[picks[1]]}"
    # Published (Assignments > Drafts), the change becomes the duty's own: the duty says who is on it.
    ctx = SimpleNamespace(store=db, view=SimpleNamespace(role=PM), snap=SimpleNamespace(mode="sample"))
    assign.publish_drafts(ctx, "assignments", [int(pending.iloc[0]["id"])], "Published: the change")
    duty = db.get("duties", 4)
    assert (duty["status"], duty["staff_id"]) == (store.PUBLISHED, picks[1])
    assert db.get("assignments", int(pending.iloc[0]["id"])) is None
    assert list(_duty_as_seen(db, by_planners=False)["staff"]) == [picks[1]]


def test_publishing_someone_added_beside_the_person_on_a_duty_keeps_them_both():
    """Only a change that takes the place of the person on a duty becomes the duty's own when it's published:
    someone added beside them ("Instead of": nobody) stays an addition, so publishing it never takes the person
    already on the duty off it."""
    from types import SimpleNamespace

    from roundup.views import assign
    db = store.Store.open("sample")
    was = db.get("duties", 4)
    staff = data.load_snapshot("sample").staff
    other = next(s for s in staff.loc[staff["role"] != "volunteer", "staff_id"] if s != was["staff_id"])
    added = db.add("assignments", PM, "Draft: someone added to a duty", created_by_role=PM, status=store.DRAFT,
                   event_id="duty-4", kind="staff", value=other, replaces="")
    ctx = SimpleNamespace(store=db, view=SimpleNamespace(role=PM), snap=SimpleNamespace(mode="sample"))
    assign.publish_drafts(ctx, "assignments", [added], "Published: someone added")
    assert db.get("duties", 4)["staff_id"] == was["staff_id"]
    assert db.get("assignments", added)["status"] == store.PUBLISHED
    assert sorted(_duty_as_seen(db, by_planners=False)["staff"]) == sorted([was["staff_id"], other])


def test_a_role_that_cannot_publish_only_ever_drafts(monkeypatch):
    # The store refuses a publish without the right, whatever the page shows.
    db = store.Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    a = db.add("assignments", PM, "Draft: someone on a lesson", event_id="e1", kind="staff", value="x",
               status="draft", created_by_role=PM)
    with pytest.raises(store.NotAllowed):
        db.publish("Staff member", "assignments", [a], "Published: someone on a lesson")
    assert db.get("assignments", a)["status"] == "draft"
