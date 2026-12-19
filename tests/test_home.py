"""Home's numbers and words agree with the lists they open (views/home.py): the day's tiles, To do, and a
staff member's or volunteer's own day.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder, and
the clock is pinned, so nothing depends on the real time of day. Sample groups and people are never named here
(their invented names may change): the sample is searched for what a test needs."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta

import pandas as pd
import pytest

from roundup import avail, data, needs, planning, rules, store, todo, ui
from roundup import config as C
from roundup.store import Store
from roundup.views import home
from roundup.views.my_schedule import given_up

from .conftest import ev, events
from .test_pages import errors, open_as
from .test_todo import NOW, PM, STAFF, TODAY, VOL, _store, ask_for_january, context, fresh

VT, LODGE, GROUPS = "Volunteer team", "Lodge & operations", "Group reservations"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day


def tiles(ctx: ui.Context, day: date) -> list[dict]:
    """The day's tiles as Home works them out: the role's bookings on the day, each ski lesson once,
    cancelled ones left out."""
    day_live = rules.active(ctx.fold_ski(ui.on_day(ctx.events, day)))
    return home.day_tiles(ctx, day_live, pd.DataFrame(columns=rules.VIOLATION_COLUMNS),
                          needs.open_needs(day_live, day, day), day)


def tile(found: list[dict], icon: str) -> dict:
    [hit] = [t for t in found if t["icon"] == icon]
    return hit


# ---------------------------------------------------------------------------
# The tiles (pure)
# ---------------------------------------------------------------------------
def test_the_approvals_tile_is_the_number_to_do_and_the_menu_show():
    """One count for what waits for a program manager's yes: avail.to_approve(avail.waiting_for(ctx)), which
    app.py also puts in the menu's "Team availability (N)"."""
    db = fresh()
    db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(0, "08:00", "16:00")], off_days=[],
                           effective_from=date(2027, 1, 4), effective_to=date(2027, 1, 31),
                           request_id=ask_for_january(db))
    ctx = context(db, PM, programs=["Recreation"])
    found = avail.waiting_for(ctx)
    approve = next(t for t in todo.items(ctx, now=NOW) if t.key == "approve")
    shown = tile(tiles(ctx, TODAY), "approve")
    assert avail.to_approve(found) == approve.count == shown["n"] == 1
    # A number and a few words on the tile; its help says in full what it counts, in To do's words.
    assert shown["label"] == "to approve" and shown["help"] == f"{avail.label(found)}."
    assert avail.label(found) == "1 availability answer to approve"


def test_red_is_a_lesson_with_no_instructor_and_a_duty_with_nobody_needs_people():
    """The red tile counted a draft duty with nobody on it as a lesson with no instructor. Red is for what an
    instructor teaches; the duty needs someone, so it is with what needs people (orange), as To do says."""
    db = fresh()
    day = date(2026, 12, 17)
    db.add("duties", PM, "Added Barn chores", title="Barn chores", kind="barn", department="Recreation",
           day=day.isoformat(), start_time="08:00", end_time="09:00")  # a draft, with nobody on it
    evs = events(ev("AR - Open Group", start=f"{day} 09:00", end=f"{day} 11:00", notes="NOT STAFFED", event_id="open"),
                 ev("AR - Pat Group", start=f"{day} 12:00", end=f"{day} 13:00", staff=["pat-ember"], event_id="pat"))
    ctx = context(db, PM, programs=["Recreation"], evs=evs)
    [duty] = [e for e in ctx.snap.events["event_id"] if e.startswith("duty-")]
    found = tiles(ctx, day)
    red, orange = tile(found, "needs"), tile(found, "volunteer")
    assert (red["n"], red["label"], red["ids"]) == (1, "no instructor", ["open"])
    assert (orange["n"], orange["label"], orange["ids"]) == (1, "needs people", [duty])
    # To do: the group needs an instructor, the duty someone on it.
    found = {t.key: t for t in todo.items(ctx, now=NOW)}
    assert found["noinst-programs"].event_ids == ("open",)
    assert found["noinst-duties or shifts"].event_ids == (duty,)


def _operations_day() -> pd.DataFrame:
    """One of each today: a lodge room, a vehicle, a room, a group; and a booking on hold next week."""
    day = TODAY.isoformat()
    return events(
        ev("Lodge Room 101 - Sample Stay", start=f"{day} 15:00", end="2026-12-17 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="stay"),
        ev("V1 - Sample Trip", start=f"{day} 09:00", end=f"{day} 12:00", event_type="vehicle", vehicles=["V1"],
           event_id="van"),
        ev("MPR1 - Sample Meeting", start=f"{day} 13:00", end=f"{day} 14:00", event_type="room booking",
           rooms=["MPR1"], event_id="room"),
        ev("FTB - Sample Troop", start=f"{day} 10:00", end=f"{day} 14:00", department="Groups & Military",
           event_id="group"),
        ev("FTB - Sample Club", start="2026-12-22 10:00", end="2026-12-22 14:00", department="Groups & Military",
           status="hold", event_id="held"),
    )


def test_lodge_and_group_tiles_say_one_in_the_singular_and_count_what_to_do_counts():
    db = fresh()
    lodge = tiles(context(db, LODGE, evs=_operations_day()), TODAY)
    assert [(t["n"], t["label"]) for t in lodge[:3]] == [(1, "lodge room"), (1, "vehicle in use"),
                                                         (1, "room booking")]
    groups_ctx = context(db, GROUPS, evs=_operations_day())
    groups = tiles(groups_ctx, TODAY)
    # Groups, then what's on hold or requested over the two weeks To do follows up on, then lodge rooms (not the
    # same groups counted again as "programs, groups & lessons").
    assert [(t["n"], t["label"]) for t in groups[:3]] == [(1, "group"), (1, "to follow up"), (1, "lodge room")]
    assert groups[1]["ids"] == ["held"] and f"on hold or requested from this day through the next {todo.HOLD_DAYS}" \
        in groups[1]["help"]
    [hold] = [t for t in todo.items(groups_ctx, now=NOW) if t.key == "holds"]
    assert hold.count == groups[1]["n"] and hold.event_ids == ("held",)
    # One booking: its day once (in when), its title as the detail.
    assert (hold.title, hold.when, hold.detail) == ("Follow up on 1 booking on hold or requested", "Tue, Dec 22",
                                                    "FTB - Sample Club")


# ---------------------------------------------------------------------------
# A volunteer's and a staff member's own Home (the pages)
# ---------------------------------------------------------------------------
def _merged(db: Store, snap: data.Snapshot) -> tuple[data.Snapshot, planning.Plans]:
    """The sample with the store's published plans in it, as a staff member or volunteer sees it."""
    plans = planning.Plans.from_store(db).published_only()
    return replace(snap, events=planning.merge(snap.events, plans, snap.staff)), plans


def _person(snap: data.Snapshot, plans: planning.Plans, role: str, staff_id: str) -> ui.Context:
    names = dict(zip(snap.staff["staff_id"], snap.staff["name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, staff_id=staff_id, staff_name=names.get(staff_id, "")),
                      default_day=TODAY, store=None, plans=plans)


def _free_volunteer(sample: data.Snapshot) -> str | None:
    """A sample volunteer with nothing to do and nothing booked from today through the next 7 days."""
    snap, plans = _merged(Store.open("sample"), sample)
    last = TODAY + timedelta(days=7)
    week = rules.active(ui.in_range(snap.events, TODAY, last))
    for sid in snap.staff.loc[snap.staff["role"] == "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, VOL, sid)
        if not planning.on_mask(week, sid).any() and given_up(ctx, sid, TODAY, last).empty \
                and not todo.items(ctx, now=NOW):
            return sid
    return None


def _words(at) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button])


def _h2s(at) -> list[str]:
    return [h for m in at.markdown for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value)]


def test_a_volunteer_sees_one_empty_state_then_the_spot_they_picked_up(monkeypatch, sample_snapshot):
    """With nothing to do and nothing booked: one empty state with the next step, not three in a row. After
    picking up a spot, Home never says there's nothing on their schedule, and the spot is under Coming up as a
    button that opens its details."""
    sid = _free_volunteer(sample_snapshot)
    if sid is None:
        pytest.skip("No sample volunteer is free this week")
    at = open_as(monkeypatch, "home", VOL, view_volunteer=sid)
    assert errors(at) == []
    shown = _words(at)
    assert "Nothing booked" in shown and "Nothing on your schedule" not in shown
    assert "Tell us when you're free" in [p.proto.label for p in at.get("page_link")]
    assert "Coming up" not in _h2s(at)
    # A spot short of volunteers in the next 7 days, offered to them by the volunteer team, and picked up.
    db = _store(at)
    snap, _ = _merged(db, sample_snapshot)
    spots = needs.open_needs(snap.events, TODAY + timedelta(days=1), TODAY + timedelta(days=7))
    spots = spots[spots["kind"] == "volunteers"]
    if spots.empty:
        pytest.skip("No volunteer spot open in the sample this week")
    eid = str(spots.iloc[0]["event_id"])
    db.offer_shift(VT, eid, "volunteers", [sid])
    offer = db.rows("shift_offers").iloc[-1]
    assert db.take_offer(VOL, sid, int(offer["id"])) == store.TAKE_OK
    at.run()
    assert errors(at) == []
    shown = _words(at)
    assert "Nothing booked" not in shown and "Nothing else" not in shown and "in the dates loaded" not in shown
    assert "Coming up" in _h2s(at)
    start = pd.Timestamp(snap.events.set_index("event_id").loc[eid, "start"])
    [card] = [b for b in at.button if str(b.key or "").startswith("evb-")]
    assert card.label.startswith(f"**{start:%a %b} {start.day} · ")  # Coming up: its day first
    card.click().run()
    assert errors(at) == []
    assert at.session_state["_rb_dialog"]["ids"] == [eid]


def test_someone_who_cant_make_a_shift_still_sees_it_on_home_and_can_take_it_back(monkeypatch, sample_snapshot):
    """After "Can't make it" the shift was only on My schedule. Home keeps it, muted, saying so, with
    "I can make it after all"."""
    gone = planning.declines(planning.Plans.from_store(Store.open("sample"))).iloc[0]
    eid, sid = str(gone["event_id"]), str(gone["staff_id"])
    day = pd.Timestamp(sample_snapshot.events.set_index("event_id").loc[eid, "start"]).date()
    staff = sample_snapshot.staff.set_index("staff_id")
    role, key = (VOL, "view_volunteer") if staff.loc[sid, "role"] == "volunteer" else (STAFF, "view_person")
    at = open_as(monkeypatch, "home", role, {"day": day.isoformat()}, **{key: sid})
    assert errors(at) == []
    [card] = [b for b in at.button if "You said you can't make it" in b.label]
    assert str(card.key).startswith("evb-")
    [back] = [b for b in at.button if b.label == "I can make it after all"]
    back.click().run()
    assert errors(at) == []
    assert planning.answer_for(planning.Plans.from_store(_store(at)), eid, sid) == "confirmed"
    assert not any("You said you can't make it" in b.label for b in at.button)
