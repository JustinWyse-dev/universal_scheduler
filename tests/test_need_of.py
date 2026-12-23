"""What one booking needs (fixes.need_of): the Assign pop-up's header, Details' buttons and Conflicts' Fix it all
start from it (views/fill.py). Someone on it who is on time off then is a swap, so the time-off conflict settles
with the pick; someone who said they can't make it is off it already, so the need is an add; a hit about a room, a
vehicle or a horse on it is that kind of need in its place; volunteers are a count, offered and never picked.
Invented data only: the committed sample, the clock pinned to Wednesday, December 16, 2026 at 7 AM."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from roundup import away, data, fixes, needs, planning, rules, store, ui
from roundup import config as C
from roundup.people import short_name
from roundup.views import conflicts

PM = "Program manager"
TODAY = date(2026, 12, 16)
WEEK_END = pd.Timestamp("2026-12-21")


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


@pytest.fixture
def ctx() -> ui.Context:
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", PM, db)
    return ui.Context(snap, violations, attention, ui.View(role=PM), TODAY, db, plans, db.version())


def _week(ctx: ui.Context) -> list[dict]:
    evs = ctx.snap.events
    return evs[(evs["start"] >= pd.Timestamp(TODAY)) & (evs["start"] < WEEK_END)].sort_values("start").to_dict(
        "records")


def _need_of(ctx: ui.Context, ev: dict) -> list[dict]:
    return fixes.need_of(ev, ctx.violations, staff=ctx.snap.staff, resources=ctx.snap.resources)


def _hit(ctx: ui.Context, key: str) -> dict:
    return ctx.violations[ctx.violations["key"] == key].iloc[0].to_dict()


def test_someone_on_time_off_is_a_swap_that_settles_the_time_off_conflict(ctx):
    found = [(ev, n) for ev in _week(ctx) for n in _need_of(ctx, ev)
             if n["kind"] == "instructor" and n["replaces"] and ev["event_type"] != "time off"
             and any(k.startswith("on_time_off|") for k in n["settles"])]
    assert found, "the sample plants a lesson whose instructor is on time off (away.py's mark)"
    names = dict(zip(ctx.snap.staff["staff_id"], ctx.snap.staff["name"]))
    for ev, need in found:
        assert need["replaces"] in away.who(ev) and need["replaces"] in ev["staff"]
        assert need["why"] == f"{short_name(names[need['replaces']])} is on time off then."  # never a reason
        for key in need["settles"]:
            hit = _hit(ctx, key)
            assert ev["event_id"] in hit["event_ids"] and hit["rule_id"] in fixes.PICK_RULES
        # The best fit takes their place: the rows replace them, so the time-off conflict goes with it.
        fit, new, person = fixes.best_add(ev, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans,
                                          instead_of=need["replaces"])
        assert fit.rows == ({"event_id": ev["event_id"], "kind": "staff", "value": person["staff_id"],
                             "replaces": need["replaces"]},)
        assert fit.label.startswith("Swap in ")
        trial = planning.Trial(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans,
                               pd.Timestamp(ev["start"]).date())
        _, after = trial.after(list(fit.rows))
        assert not set(need["settles"]) & set(after["key"]), ev["title"]
        # Added beside them instead (the old best fit), the time-off conflict stays.
        _, beside = trial.after([{**fit.rows[0], "replaces": ""}])
        assert set(k for k in need["settles"] if k.startswith("on_time_off|")) <= set(beside["key"]), ev["title"]


def test_someone_who_cant_make_it_is_an_add(ctx):
    gone = planning.declines(ctx.plans).iloc[0]
    ev = ctx.event(str(gone["event_id"]))
    ev = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    assert str(gone["staff_id"]) not in ev["staff"]  # off it already (planning._apply_declines)
    [need] = [n for n in _need_of(ctx, ev) if n["kind"] in ("instructor", "staff")]
    names = dict(zip(ctx.snap.staff["staff_id"], ctx.snap.staff["name"]))
    assert need["replaces"] == "" and need["settles"] == []
    assert need["why"] == f"{short_name(names[str(gone['staff_id'])])} can't make it."  # no reason, no note


@pytest.mark.parametrize("rule_id, kind", [("room_closed", "room"), ("vehicle_double_booked", "vehicle")])
def test_a_room_or_vehicle_hit_is_that_kind_of_need_in_its_place(ctx, rule_id, kind):
    hits = ctx.violations[(ctx.violations["rule_id"] == rule_id) & (ctx.violations["date"] >= TODAY)]
    assert not hits.empty, f"the sample plants a {rule_id} hit"
    checked = 0
    for hit in hits.to_dict("records"):
        for eid in hit["event_ids"]:
            ev = ctx.event(eid)
            if ev is None:
                continue
            ev = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
            got = [n for n in _need_of(ctx, ev) if hit["key"] in n["settles"]]
            if ev["event_type"] in fixes.NEVER_FILLED:
                assert _need_of(ctx, ev) == [], ev["title"]  # the closure itself never moves
                continue
            [need] = got
            column = planning.KIND_COLUMN[kind]
            assert need["kind"] == kind and need["replaces"] in ev[column] and need["count"] == 1
            assert need["replaces"] == fixes.replaces_of(hit, ev, kind, ctx.snap.staff, ctx.snap.resources)
            assert need["why"] == fixes.why_of(hit, kind, need["replaces"], ctx.snap.staff)
            assert need["why"].endswith("then.") and str(hit["subject"]) in need["why"]
            checked += 1
    assert checked


def test_a_lesson_with_more_riders_than_horses_needs_a_horse(ctx):
    evs = ctx.snap.events
    lesson = evs[(evs["source"] == "equestrian_schedule") & evs["booked"].notna()
                 & (evs["equipment"].map(len) > 0)].iloc[0].to_dict()
    short = {**lesson, "equipment": list(lesson["equipment"])[:-1]}
    [need] = [n for n in fixes.need_of(short) if n["kind"] == "horse"]
    riders, horses = int(lesson["booked"]), len(short["equipment"])
    assert (need["count"], need["replaces"]) == (riders - horses, "")
    assert need["why"] == f"{riders} rider{'s' if riders != 1 else ''}, {horses} horse{'s' if horses != 1 else ''} assigned."
    assert fixes.FORM_KIND["horse"] == "horse"


def test_volunteers_are_a_count_never_a_pick(ctx):
    found = [n for ev in _week(ctx) for n in _need_of(ctx, ev) if n["kind"] == "volunteers"]
    assert found
    assert all(n["count"] >= 1 and n["replaces"] == "" and n["settles"] == [] for n in found)
    assert "volunteers" not in fixes.FORM_KIND  # the Assign pop-up never picks a volunteer: offered only


def test_time_off_a_closure_a_banner_a_meeting_and_a_cancelled_booking_need_no_pick(ctx):
    base = {"event_id": "x", "source": "outlook", "title": "Something", "staff": [], "rooms": ["MPR3"],
            "vehicles": [], "equipment": [], "notes": "NOT STAFFED", "tags": [], "program_code": "AR",
            "department": "Recreation", "start": pd.Timestamp("2026-12-16 09:00"),
            "end": pd.Timestamp("2026-12-16 10:00"), "status": "confirmed"}
    for kind in fixes.NEVER_FILLED:
        assert fixes.need_of({**base, "event_type": kind}, ctx.violations) == [], kind
    assert fixes.need_of({**base, "event_type": "day group", "status": "cancelled"}) == []
    assert fixes.need_of({**base, "event_type": "day group"})  # the same booking, live: it needs someone


def test_conflicts_keeps_thin_wrappers_over_fix_kind_and_replaces_of(ctx):
    for rule_id in rules.RULE_NAMES:
        assert conflicts._fix_kind(rule_id) == fixes.fix_kind(rule_id)
    assert fixes.fix_kind("room_closed") == "room" and fixes.fix_kind("on_time_off") == "staff"
    assert fixes.fix_kind("weekly_hours") == "staff" and fixes.fix_kind("block_capacity") == ""
    hit = ctx.violations[ctx.violations["rule_id"] == "on_time_off"].iloc[0].to_dict()
    ev = next(e for e in (ctx.event(i) for i in hit["event_ids"]) if e is not None and e["event_type"] != "time off")
    ev = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    assert conflicts._replaces(hit, ev, "staff", ctx) == fixes.replaces_of(hit, ev, "staff", ctx.snap.staff,
                                                                         ctx.snap.resources) != ""


def test_why_says_what_is_so_never_a_reason():
    staff = pd.DataFrame([{"staff_id": "pat-example", "name": "Pat Example"}])
    hit = {"rule_id": "on_time_off", "subject": "Pat Example", "rule": "Scheduled on time off"}
    assert fixes.why_of(hit, "staff", "pat-example", staff) == "Pat E. is on time off then."
    assert fixes.why_of({**hit, "rule_id": "weekly_hours", "rule": "Over weekly hours"}, "staff", "pat-example",
                        staff) == "Pat E.: Over weekly hours."
    assert fixes.why_of({"rule_id": "vehicle_double_booked", "subject": "Van 9"}, "vehicle", "V9") == \
        "Van 9 is double-booked then."
    assert fixes.why_of(hit, "staff", "nobody-known", staff) == "Someone is on time off then."  # never an id
