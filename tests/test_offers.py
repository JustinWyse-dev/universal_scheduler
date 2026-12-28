"""Open shifts offered to people (roundup/offers.py; store.Store.offer_shift, take_offer, pass_offer and
withdraw_offer; "Pick it up" on Home and "Offer" on Open needs). Invented data only; the pages run in
sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import html
import re
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, needs, offers, people, planning, readiness, store, todo, ui
from roundup.store import NotAllowed, NotFree
from roundup.views import offer as offer_view

from .conftest import ev, events, person, staff_df
from .test_pages import errors, run_page
from .test_todo import NOW, PM, STAFF, VOL, _button, _store, context, fresh

VT = "Volunteer team"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    # The clock is pinned: nothing here depends on the real time of day.
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def crew() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("ash-cedar", name="Ash Cedar"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False),
                    person("rue-aster", role="volunteer", name="Rue Aster", hourly=False))


def shifts() -> pd.DataFrame:
    """A group nobody is on, Pat's group at the same time, and a lesson short of two volunteers."""
    return events(
        ev("AR - Open Group", start="2026-12-18 09:00", end="2026-12-18 11:00", notes="NOT STAFFED", event_id="open"),
        ev("AR - Pat Group", start="2026-12-18 10:00", end="2026-12-18 12:00", staff=["pat-ember"], event_id="pat"),
        ev("HR - Sample Lesson", start="2026-12-19 10:00", end="2026-12-19 11:00", event_type="session",
           staff=["sky-larch"], notes="Volunteers: 2 needed", event_id="lesson"),
    )


def ctx_for(db: store.Store, role: str, staff_id: str = ""):
    return context(db, role, staff_id, programs=["Recreation"] if role == PM else (), evs=shifts(), staff=crew())


def offer_id(db: store.Store, staff_id: str, event_id: str) -> int:
    rows = db.rows("shift_offers")
    return int(rows[(rows["staff_id"] == staff_id) & (rows["event_id"] == event_id)].iloc[-1]["id"])


def picks(db: store.Store, role: str, staff_id: str) -> list[todo.Todo]:
    return [t for t in todo.items(ctx_for(db, role, staff_id), now=NOW) if t.key.startswith("offer-")]


# ---------------------------------------------------------------------------
# Offering
# ---------------------------------------------------------------------------
def test_a_program_manager_offers_an_open_group_to_the_people_free_then():
    db = fresh()
    ctx = ctx_for(db, PM)
    group = ctx.by_id["open"]
    assert offers.offerable(group) == [("staff", 1)]
    who = list(offers.who_could_take(ctx.snap.events, ctx.snap.staff, group, "staff", ctx.plans)["staff_id"])
    # Pat has a group then; volunteers are never offered a staffing need.
    assert sorted(who) == ["ash-cedar", "sky-larch"]
    batch = db.offer_shift(PM, "open", "staff", who, summary="Offered AR - Open Group to 2 people")
    rows = db.rows("shift_offers")
    assert batch and list(rows["batch"].unique()) == [batch]
    assert sorted(rows["staff_id"]) == sorted(who) and set(rows["status"]) == {"open"} and set(rows["spots"]) == {1}
    assert set(rows["offered_by_role"]) == {PM}
    log = db.rows("audit_log")
    assert list(log["action"]) == ["offered"] and log.iloc[0]["summary"] == "Offered AR - Open Group to 2 people"
    # Asking again leaves out the people still asked; a new person joins the same offer.
    assert db.offer_shift(PM, "open", "staff", who) == ""
    assert db.offer_shift(PM, "open", "staff", ["sky-larch", "pat-ember"]) == batch
    assert len(db.rows("shift_offers")) == 3
    # Each person asked sees it near the top of Home, with the need in plain words.
    [pick] = picks(db, STAFF, "sky-larch")
    assert (pick.title, pick.action, pick.icon) == ("Pick up Archery · Open Group", "offer", "add")
    assert pick.detail.endswith("· needs someone on it") and pick.offer_id == offer_id(db, "sky-larch", "open")
    # The manager's view: offered, waiting.
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert b["state"] == "open" and offers.status_words(b, str) == "Offered to 3 people · waiting"


def test_only_planners_offer_shifts_and_the_volunteer_team_only_volunteer_spots():
    # Program managers, and Leadership, which fixes problems the way they do (Dec 21, 2026).
    for role in (PM, "Leadership"):
        assert all(store.can_offer(role, k) for k in store.OFFER_KINDS)
    assert [k for k in store.OFFER_KINDS if store.can_offer(VT, k)] == ["volunteers"]
    for role in (STAFF, VOL, "Lodge & operations", "Group reservations"):
        assert not any(store.can_offer(role, k) for k in store.OFFER_KINDS), role
    db = fresh()
    for role in (STAFF, VOL, "Lodge & operations"):
        with pytest.raises(NotAllowed):
            db.offer_shift(role, "open", "staff", ["sky-larch"])
    with pytest.raises(NotAllowed):
        db.offer_shift(VT, "open", "staff", ["sky-larch"])
    with pytest.raises(ValueError):
        db.offer_shift(PM, "open", "horse", ["sky-larch"])
    assert db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"])
    assert db.rows("shift_offers").iloc[0]["kind"] == "volunteers"


def test_a_draft_duty_is_published_before_it_can_be_offered():
    # People only see what's published, so a draft would never reach the people asked.
    duty = ev("Barn chores", start="2026-12-18 07:00", end="2026-12-18 09:00", source="roundup", event_type="duty",
              notes="NOT STAFFED: needs someone", status="draft", event_id="duty-1")
    assert offers.offerable(events(duty).iloc[0].to_dict()) == []
    assert offers.offerable(events({**duty, "status": "confirmed"}).iloc[0].to_dict()) == [("staff", 1)]


# ---------------------------------------------------------------------------
# Picking it up: first come, first served
# ---------------------------------------------------------------------------
def test_the_first_to_confirm_gets_it_and_the_others_see_it_taken():
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch", "ash-cedar"])
    sky, ash = offer_id(db, "sky-larch", "open"), offer_id(db, "ash-cedar", "open")
    with pytest.raises(NotAllowed):
        db.take_offer(STAFF, "ash-cedar", sky)  # only the person asked can pick up their offer
    assert db.take_offer(STAFF, "sky-larch", sky, what="AR - Open Group", who="Sky L.") == store.TAKE_OK
    # Sky is on it, published (as the Assign page would) and confirmed.
    a = db.rows("assignments").iloc[-1]
    assert (a["event_id"], a["kind"], a["value"], a["status"], a["created_by_role"]) == (
        "open", "staff", "sky-larch", "published", STAFF)
    c = db.rows("confirmations").iloc[-1]
    assert (c["event_id"], c["staff_id"], c["state"]) == ("open", "sky-larch", "confirmed")
    assert db.get("shift_offers", sky)["status"] == "taken" and db.get("shift_offers", ash)["status"] == "gone"
    assert "taken" in list(db.rows("audit_log")["action"])
    # Too late for Ash: told it's taken, and nothing is written.
    assert db.take_offer(STAFF, "ash-cedar", ash) == store.TAKE_TAKEN
    assert len(db.rows("assignments")) == 1
    [gone] = picks(db, STAFF, "ash-cedar")
    assert (gone.title, gone.info, gone.action) == ("Taken: Archery · Open Group", True, "details")
    assert gone.detail.endswith("someone else picked it up first")
    assert picks(db, STAFF, "sky-larch") == []  # Sky is on it now: nothing to pick up
    # The group is staffed everywhere now; the manager sees who took it.
    pm = ctx_for(db, PM)
    assert offers.offerable(pm.by_id["open"]) == [] and "sky-larch" in pm.by_id["open"]["staff"]
    [b] = offers.batches(pm.plans)
    assert b["state"] == "taken" and offers.status_words(b, lambda s: pm.staff_name(s)) == "Taken by Sky Larch"
    assert not any(t.title == "Find an instructor for Archery · Open Group" for t in todo.items(pm, now=NOW))


def test_filled_another_way_says_filled_not_taken():
    """Nobody asked picked it up, so it isn't "Taken": still open with its need filled another way (a
    published assignment), or closed as filled, it says "Filled", for the person's information."""
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
           status="published", created_by_role=PM)
    [t] = picks(db, STAFF, "sky-larch")
    assert (t.title, t.info, t.action, t.offer_id) == ("Filled: Archery · Open Group", True, "details", 0)
    assert t.detail.endswith("filled another way, so it doesn't need anyone now") and "Taken" not in t.title
    # Closed as filled (store.close_filled_offers), it reads the same: it never drops out unexplained.
    assert db.close_filled_offers(PM, "open", "staff", "Closed the offer of AR - Open Group") == 1
    assert db.rows("shift_offers").iloc[0]["status"] == store.OFFER_FILLED
    assert [(x.key, x.title) for x in picks(db, STAFF, "sky-larch")] == [
        (f"offer-filled-{offer_id(db, 'sky-larch', 'open')}", "Filled: Archery · Open Group")]


def test_no_thanks_clears_it_and_the_manager_can_withdraw_the_rest():
    db = fresh()
    batch = db.offer_shift(PM, "open", "staff", ["sky-larch", "ash-cedar"])
    sky, ash = offer_id(db, "sky-larch", "open"), offer_id(db, "ash-cedar", "open")
    with pytest.raises(NotAllowed):
        db.pass_offer(STAFF, "ash-cedar", sky)
    db.pass_offer(STAFF, "sky-larch", sky)
    assert db.get("shift_offers", sky)["status"] == "passed"
    assert picks(db, STAFF, "sky-larch") == []
    assert [t.title for t in picks(db, STAFF, "ash-cedar")] == ["Pick up Archery · Open Group"]
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert offers.status_words(b, str) == "Offered to 2 people · waiting · 1 said no thanks"
    for role in (STAFF, VT):
        with pytest.raises(NotAllowed):
            db.withdraw_offer(role, batch)
    assert db.withdraw_offer(PM, batch) == 1
    assert db.get("shift_offers", ash)["status"] == "withdrawn" and picks(db, STAFF, "ash-cedar") == []
    assert db.withdraw_offer(PM, batch) == 0  # nothing left to withdraw
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert b["state"] == "withdrawn" and offers.status_words(b, str) == "Withdrawn"
    assert [r["action"] for r in db.rows("audit_log").to_dict("records")] == ["offered", "passed", "withdrawn"]


def test_picking_it_up_checks_again_that_the_person_is_still_free():
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    oid = offer_id(db, "sky-larch", "open")

    def busy(staff_id: str, event_id: str) -> str:
        ctx = ctx_for(db, STAFF, staff_id)
        return offers.clash(ctx.snap.events, ctx.plans, staff_id, ctx.by_id[event_id])

    assert busy("sky-larch", "open") == ""
    # Since it was offered, Sky was put on Pat's group, at the same time.
    a = db.add("assignments", PM, "Sky on Pat's group", event_id="pat", kind="staff", value="sky-larch",
               status="published", created_by_role=PM)
    assert busy("sky-larch", "open") == "you're on AR - Pat Group then (10:00 AM–12:00 PM)"
    with pytest.raises(NotFree, match="AR - Pat Group"):
        db.take_offer(STAFF, "sky-larch", oid, busy=busy)
    assert db.get("shift_offers", oid)["status"] == "open"  # still open for everyone asked
    assert list(db.rows("assignments")["event_id"]) == ["pat"] and db.rows("confirmations").empty
    # Off that day instead: same answer in plain words, never a reason.
    db.remove("assignments", a, PM, "Sky off Pat's group")
    db.add("availability_exceptions", PM, "Time off", staff_id="sky-larch", day=date(2026, 12, 18), kind="off",
           status="approved")
    assert busy("sky-larch", "open") == "you have time off that day"
    with pytest.raises(NotFree):
        db.take_offer(STAFF, "sky-larch", oid, busy=busy)
    # A work shift that covers the time is fine (as in "Who could cover").
    shift = events(ev("Staff shift", start="2026-12-18 08:00", end="2026-12-18 16:00", event_type="staff shift",
                      staff=["ash-cedar"], event_id="s"), *shifts().to_dict("records"))
    assert offers.clash(shift, None, "ash-cedar", shift.set_index("event_id").loc["open"].to_dict()
                        | {"event_id": "open"}) == ""


# ---------------------------------------------------------------------------
# Instructor and volunteer needs
# ---------------------------------------------------------------------------
def test_an_instructor_need_is_offered_as_one_and_shows_to_the_people_asked():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "pat", store.DECLINED)
    group = ctx_for(db, PM).by_id["pat"]
    assert offers.offerable(group) == [("instructor", 1)]
    db.offer_shift(PM, "pat", "instructor", ["ash-cedar"])
    [t] = picks(db, STAFF, "ash-cedar")
    assert t.title == "Pick up Archery · Pat Group" and t.detail.endswith("· needs an instructor")
    # Saved as the wrong kind ("staff"), the person asked would see it as taken: the kind matters.
    assert offers.still_needed(group, "staff") == 0 and offers.still_needed(group, "instructor") == 1
    assert db.take_offer(STAFF, "ash-cedar", t.offer_id) == store.TAKE_OK
    group = ctx_for(db, PM).by_id["pat"]
    assert offers.offerable(group) == [] and "ash-cedar" in group["staff"]
    assert planning.UNCOVERED_TAG not in group["tags"]


def test_volunteer_spots_go_to_the_volunteers_free_then_and_fill_one_by_one():
    db = fresh()
    ctx = ctx_for(db, VT)
    lesson = ctx.by_id["lesson"]
    assert offers.offerable(lesson) == [("volunteers", 2)]
    free = offers.who_could_take(ctx.snap.events, ctx.snap.staff, lesson, "volunteers", ctx.plans)
    assert list(free["name"]) == ["Rue Aster", "Wren Vale"]  # volunteers only, by name
    db.offer_shift(VT, "lesson", "volunteers", list(free["staff_id"]), spots=2)
    [t] = picks(db, VOL, "wren-vale")
    # To do says the title as Home does (words.title): "HR" is a code Roundup doesn't know, so it is left out.
    assert t.title == "Pick up Sample Lesson" and t.detail.endswith("· needs a volunteer")
    # Once it's answered, the row keeps its time and place: picking it up settles what it needed.
    assert t.settled and t.detail == f"{t.settled} · needs a volunteer"
    assert db.take_offer(VOL, "wren-vale", t.offer_id) == store.TAKE_OK
    # One spot left: Rue can still pick it up; the lesson needs one more volunteer.
    assert offers.offerable(ctx_for(db, PM).by_id["lesson"]) == [("volunteers", 1)]
    [t] = picks(db, VOL, "rue-aster")
    assert t.action == "offer"
    assert db.take_offer(VOL, "rue-aster", t.offer_id) == store.TAKE_OK
    lesson = ctx_for(db, PM).by_id["lesson"]
    # They fill the spots; they're never listed as the lesson's staff (nor its instructor).
    assert offers.offerable(lesson) == [] and lesson["staff"] == ["sky-larch"]
    assert sorted(planning.volunteers_added(lesson)) == ["rue-aster", "wren-vale"]
    assert set(db.rows("shift_offers")["status"]) == {"taken"}
    assert set(db.rows("assignments")["kind"]) == {store.VOLUNTEER}
    # A volunteer busy then isn't offered it.
    later = events(ev("HR - Other Lesson", start="2026-12-19 10:30", end="2026-12-19 11:30", event_type="session",
                      staff=["rue-aster"], event_id="other"), *shifts().to_dict("records"))
    plain = later.set_index("event_id").loc["lesson"].to_dict() | {"event_id": "lesson"}
    assert offers.free_volunteers(later, crew(), plain["start"], plain["end"]) == ["wren-vale"]


def test_a_volunteer_who_picks_up_a_spot_is_counted_and_never_named(monkeypatch):
    # Real data with volunteer names off: nobody else's screen, nor the audit log, names her, and she never
    # becomes the lesson's staff (the Equestrian Day sheet's Instructor column and Who's working read it).
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    db = fresh()
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"], spots=2)
    [t] = picks(db, VOL, "wren-vale")
    assert db.take_offer(VOL, "wren-vale", t.offer_id, what="HR - Sample Lesson", who="Wren V.") == store.TAKE_OK
    a = db.rows("assignments").iloc[-1]
    assert (a["kind"], a["value"], a["status"]) == (store.VOLUNTEER, "wren-vale", "published")
    for role, sid in ((PM, ""), (VT, ""), (STAFF, "sky-larch"), ("Leadership", "")):
        ctx = ctx_for(db, role, sid)
        ctx.snap.mode = "real"
        assert not ctx.volunteer_names_ok
        lesson = ctx.by_id["lesson"]
        assert lesson["staff"] == ["sky-larch"] and offers.offerable(lesson) == [("volunteers", 1)]
        lines = [text for _, text in ui.plan_lines(lesson, ctx)]
        assert "A volunteer picked up a volunteer spot (published)" in lines, role
        shown = " ".join(lines + [x for v in people.who(lesson, ctx.roster).values() for x in v]
                         + [f"{x.title} {x.detail}" for x in todo.items(ctx, now=NOW)])
        assert "Wren" not in shown and "wren" not in shown, role
    [b] = offers.batches(ctx_for(db, VT).plans)
    assert offers.status_words(b, lambda s: "Wren V.") == ("Offered to 1 volunteer · taken by a volunteer, 1 more place "
                                                         "to fill")
    assert not db.rows("audit_log")["summary"].str.contains("Wren").any()
    # Her own schedule still has it.
    mine = ctx_for(db, VOL, "wren-vale")
    assert planning.on_it(mine.by_id["lesson"], "wren-vale") and "lesson" in set(mine.events["event_id"])


def test_a_duty_picked_up_is_staffed_and_leaves_open_needs_and_to_do():
    db = fresh()
    duty = db.add("duties", PM, "Barn chores", title="Barn chores", kind="barn", department="Recreation",
                  day="2026-12-18", start_time="13:00", end_time="14:00", staff_id="", location="Barn",
                  status="published", created_by_role=PM)
    eid = f"duty-{duty}"
    pm = ctx_for(db, PM)
    assert offers.offerable(pm.by_id[eid]) == [("staff", 1)]
    assert any(eid in x.event_ids for x in todo.items(pm, now=NOW))
    db.offer_shift(PM, eid, "staff", ["ash-cedar"])
    [t] = picks(db, STAFF, "ash-cedar")
    assert db.take_offer(STAFF, "ash-cedar", t.offer_id, what="Barn chores", who="Ash C.") == store.TAKE_OK
    row = db.get("duties", duty)
    assert (row["staff_id"], row["status"]) == ("ash-cedar", "published")
    pm = ctx_for(db, PM)
    d = pm.by_id[eid]
    assert d["staff"] == ["ash-cedar"] and "NOT STAFFED" not in d["notes"]
    assert eid not in set(needs.open_needs(pm.snap.events)["event_id"])
    assert not any(eid in x.event_ids for x in todo.items(pm, now=NOW))
    assert picks(db, STAFF, "ash-cedar") == [] and planning.answer_for(pm.plans, eid, "ash-cedar") == "confirmed"


def test_a_duty_whose_person_cant_make_it_can_be_picked_up(planner_view):
    """Pat says they can't make a published duty: it's taken off them (planning._apply_declines), needs someone
    and can be offered. The duty's own row still names Pat, but that isn't someone on it: the first to pick it up
    goes on the duty in Pat's place, and nothing is left to offer or to find someone for."""
    db = fresh()
    duty = db.add("duties", PM, "Barn chores", title="Barn chores", kind="barn", department="Recreation",
                  day="2026-12-18", start_time="13:00", end_time="14:00", staff_id="pat-ember", location="Barn",
                  status="published", created_by_role=PM)
    eid = f"duty-{duty}"
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", eid, store.DECLINED)
    pm = ctx_for(db, PM)
    assert pm.by_id[eid]["staff"] == [] and offers.offerable(pm.by_id[eid]) == [("staff", 1)]
    assert any(t.title == "Find someone else for Barn chores" for t in todo.items(pm, now=NOW))
    db.offer_shift(PM, eid, "staff", ["ash-cedar"])
    got = db.take_offer(STAFF, "ash-cedar", offer_id(db, "ash-cedar", eid), what="Barn chores", who="Ash C.",
                        needed=offer_view.still_needed_now(db, "sample"))
    assert got == store.TAKE_OK
    row = db.get("duties", duty)
    assert (row["staff_id"], row["status"]) == ("ash-cedar", "published")
    assert set(db.rows("shift_offers")["status"]) == {store.OFFER_TAKEN}
    pm = ctx_for(db, PM)
    d = pm.by_id[eid]
    assert d["staff"] == ["ash-cedar"] and offers.offerable(d) == []
    assert eid not in set(needs.open_needs(pm.snap.events)["event_id"])
    # Pat's answer stands (Details still says Pat can't make it), but nobody is left to find for the duty.
    assert planning.answer_for(pm.plans, eid, "pat-ember") == store.DECLINED
    assert not any(eid in x.event_ids for x in todo.items(pm, now=NOW))
    # Someone who is on the duty and hasn't said no still fills it: an offer left open says so.
    db.offer_shift(PM, eid, "staff", ["sky-larch"])
    assert db.take_offer(STAFF, "sky-larch", offer_id(db, "sky-larch", eid)) == store.TAKE_FILLED
    assert db.get("duties", duty)["staff_id"] == "ash-cedar"


def test_someone_who_cant_make_it_is_never_offered_it_again():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "pat", store.DECLINED)
    pm = ctx_for(db, PM)
    group = pm.by_id["pat"]
    # Taken off it, Pat would look free then: never asked again, nor listed in "Who could cover".
    assert "pat-ember" not in group["staff"] and "pat-ember" in offers.decliners(group, pm.plans)
    who = offers.who_could_take(pm.snap.events, pm.snap.staff, group, "instructor", pm.plans)
    assert set(who["staff_id"]) == {"ash-cedar", "sky-larch"}
    # A volunteer who picked a spot up and then can't make it: the spot opens again, not to her.
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale", "rue-aster"], spots=2)
    db.take_offer(VOL, "wren-vale", offer_id(db, "wren-vale", "lesson"))
    db.confirm_shift(VOL, "wren-vale", "wren-vale", "lesson", store.DECLINED, volunteer=True)
    vt = ctx_for(db, VT)
    lesson = vt.by_id["lesson"]
    assert offers.offerable(lesson) == [("volunteers", 2)] and not planning.on_it(lesson, "wren-vale")
    free = offers.who_could_take(vt.snap.events, vt.snap.staff, lesson, "volunteers", vt.plans)
    assert list(free["staff_id"]) == ["rue-aster"]


# ---------------------------------------------------------------------------
# Offered again, filled another way, and people Roundup doesn't know
# ---------------------------------------------------------------------------
def test_a_shift_offered_again_shows_the_new_offer_not_the_old_one():
    db = fresh()
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale", "rue-aster"], spots=1)
    assert db.take_offer(VOL, "rue-aster", offer_id(db, "rue-aster", "lesson")) == store.TAKE_OK
    [gone] = picks(db, VOL, "wren-vale")
    assert gone.title == "Taken: Sample Lesson"  # the title as Home says it (words.title)
    # One spot is still open, so the volunteer team asks Wren again: the new offer shows, not the old one.
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"])
    [again] = picks(db, VOL, "wren-vale")
    assert again.title == "Pick up Sample Lesson" and again.offer_id == offer_id(db, "wren-vale", "lesson")


@pytest.fixture
def planner_view(monkeypatch):
    """views/offer's re-checks read the snapshot through ui.load: here, these tests' shifts and people."""
    from types import SimpleNamespace
    monkeypatch.setattr(ui, "load", lambda mode: (SimpleNamespace(events=shifts(), staff=crew()), None, None))


def test_an_offer_for_a_need_filled_another_way_closes_and_says_why(planner_view):
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch", "ash-cedar"])
    sky = offer_id(db, "sky-larch", "open")
    # The manager puts someone on it another way (an assignment, published).
    db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
           status="published", created_by_role=PM)
    # Sky tries to pick it up: told it was filled another way, and the offer closes for everyone asked.
    got = db.take_offer(STAFF, "sky-larch", sky, what="AR - Open Group", who="Sky L.",
                        needed=offer_view.still_needed_now(db, "sample"))
    assert got == store.TAKE_FILLED and set(db.rows("shift_offers")["status"]) == {store.OFFER_FILLED}
    assert offer_view.TAKE_WORDS[got].format(w="AR - Open Group") == (
        "Sorry, AR - Open Group was filled another way, so it doesn't need anyone now.")
    assert len(db.rows("assignments")) == 1
    assert [(t.title, t.info) for t in picks(db, STAFF, "sky-larch")] == [("Filled: Archery · Open Group", True)]
    # The manager's Home says so too.
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert b["state"] == "filled" and offers.status_words(b, str) == "Filled another way"


def test_back_on_a_shift_the_offers_made_while_it_was_open_close(planner_view):
    """Someone who'd said they can't make it says they can after all (views/answer.py calls close_filled):
    the shift is covered again, so the offers made while it was open close. Others are left alone."""
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "pat", store.DECLINED)
    db.offer_shift(PM, "pat", "instructor", ["ash-cedar"])
    db.offer_shift(PM, "open", "staff", ["ash-cedar"])
    assert offer_view.close_filled(db, STAFF, "sample", ["pat"]) == 0  # still needs someone: nothing closes
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "pat", store.CONFIRMED)
    assert offer_view.close_filled(db, STAFF, "sample") == 1
    status = db.rows("shift_offers").set_index("event_id")["status"]
    assert status["pat"] == store.OFFER_FILLED and status["open"] == store.OFFER_OPEN
    # Ash keeps the open group to pick up; the closed one stays, for information, as filled.
    assert [(t.title, t.info) for t in picks(db, STAFF, "ash-cedar")] == [
        ("Pick up Archery · Open Group", False), ("Filled: Archery · Pat Group", True)]
    log = db.rows("audit_log").iloc[-1]
    assert log["summary"].startswith("Closed the offer of Archery · Pat Group: it was filled another way")  # in words
    # A manager's still-open offer for a need filled since reads as filled, with nothing to withdraw.
    db.add("assignments", PM, "Sky on the open group", event_id="open", kind="staff", value="sky-larch",
           status="published", created_by_role=PM)
    [b] = [b for b, _ in offer_view.mine(ctx_for(db, PM)) if b["event_id"] == "open"]
    assert (b["state"], b["open"], offers.status_words(b, str)) == ("filled", [], "Filled another way")


def test_a_draft_fills_nothing_so_the_offer_stays_open_and_can_be_taken(planner_view):
    """The people asked never see drafts, and a draft may never be published: only a published assignment
    fills an offered shift. A draft the manager saves meanwhile (Who could cover > Assign someone) leaves the
    offer open, Withdraw included, and the person asked can still pick it up."""
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    sky = offer_id(db, "sky-larch", "open")
    db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
           status="draft", created_by_role=PM)
    pm = ctx_for(db, PM)
    assert offers.offerable(pm.by_id["open"]) == []  # covered in the manager's own view, by the draft
    # The manager's Home: still waiting, with someone to withdraw it from.
    [b] = [b for b, _ in offer_view.mine(pm) if b["event_id"] == "open"]
    assert (b["state"], b["open"], offers.status_words(b, str)) == ("open", ["sky-larch"],
                                                                      "Offered to 1 person · waiting")
    # Nothing closes it: not someone back on a shift (views/answer.py), not a pick-up elsewhere.
    assert offer_view.close_filled(db, STAFF, "sample") == 0
    assert db.get("shift_offers", sky)["status"] == store.OFFER_OPEN
    # Sky still sees it, and picking it up works.
    assert [t.title for t in picks(db, STAFF, "sky-larch")] == ["Pick up Archery · Open Group"]
    assert db.take_offer(STAFF, "sky-larch", sky, what="AR - Open Group", who="Sky L.",
                         needed=offer_view.still_needed_now(db, "sample")) == store.TAKE_OK
    a = db.rows("assignments")
    assert list(a.loc[a["status"] == "published", "value"]) == ["sky-larch"]
    [b] = [b for b, _ in offer_view.mine(ctx_for(db, PM)) if b["event_id"] == "open"]
    assert b["state"] == "taken"
    # Published, an assignment fills it, whatever drafts sit beside it.
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
           status="published", created_by_role=PM)
    db.add("assignments", PM, "Pat on the open group", event_id="open", kind="staff", value="pat-ember",
           status="draft", created_by_role=PM)
    [b] = [b for b, _ in offer_view.mine(ctx_for(db, PM)) if b["event_id"] == "open"]
    assert (b["state"], b["open"]) == ("filled", [])
    assert offer_view.close_filled(db, PM, "sample") == 1


def test_publishing_on_assignments_closes_the_offers_it_fills(planner_view):
    """Every Publish on Assignments (the Assign pop-up's "Assign and publish", the Drafts tab, a draft's card,
    the Duties tab) goes through assign.publish_drafts, which closes the offers the published plan fills: the
    people asked see "Filled" at once, not a "Pick it up" that take_offer would only refuse."""
    from roundup.views import assign
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch", "ash-cedar"])
    draft = db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
                   status="draft", created_by_role=PM)
    assert [t.title for t in picks(db, STAFF, "sky-larch")] == ["Pick up Archery · Open Group"]  # a draft fills nothing
    assert assign.publish_drafts(ctx_for(db, PM), "assignments", [draft], "Published: Ash on the open group") == 2
    assert db.get("assignments", draft)["status"] == "published"
    assert set(db.rows("shift_offers")["status"]) == {store.OFFER_FILLED}
    assert [(t.title, t.info) for t in picks(db, STAFF, "sky-larch")] == [("Filled: Archery · Open Group", True)]
    assert picks(db, STAFF, "ash-cedar") == []  # Ash is on it now
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert b["state"] == "filled" and offers.status_words(b, str) == "Filled another way"
    # A duty is its own shift ("duty-<id>"): someone put on it in a draft, then published, closes its offer too.
    duty = db.add("duties", PM, "Barn chores", title="Barn chores", kind="barn", department="Recreation",
                  day="2026-12-18", start_time="13:00", end_time="14:00", staff_id="", location="Barn",
                  status="published", created_by_role=PM)
    db.offer_shift(PM, f"duty-{duty}", "staff", ["sky-larch"])
    db.update("duties", duty, PM, "Draft: Ash on Barn chores", staff_id="ash-cedar", status="draft")
    assert assign.close_offers(db, PM, "sample", "duties", [duty]) == 0  # still a draft: nothing closes
    assert assign.publish_drafts(ctx_for(db, PM), "duties", [duty], "Published 1 duty") == 1
    assert db.get("shift_offers", offer_id(db, "sky-larch", f"duty-{duty}"))["status"] == store.OFFER_FILLED
    # Publishing what fills no offered shift closes nothing.
    other = db.add("assignments", PM, "Sky on Pat's group", event_id="pat", kind="staff", value="sky-larch",
                   status="draft", created_by_role=PM)
    assert assign.publish_drafts(ctx_for(db, PM), "assignments", [other], "Published: Sky on Pat's group") == 0


def test_someone_roundup_doesnt_know_is_someone_never_an_id():
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch", "gone-person"])
    assert db.take_offer(STAFF, "gone-person", offer_id(db, "gone-person", "open")) == store.TAKE_OK
    pm = ctx_for(db, PM)
    [b] = offers.batches(pm.plans)
    assert offers.status_words(b, lambda s: offer_view._name(pm, s)) == "Taken by someone"
    assert ui.person_words(pm, "gone-person") == "someone" and ui.name_or_someone(pm, "sky-larch") == "Sky L."
    [row] = planning.answers_on(pm.plans, "open")
    assert ui.answer_line(pm, row) == "Someone confirmed"
    lines = [text for _, text in ui.plan_lines(pm.by_id["open"], pm)]
    assert "Someone assigned (published)" in lines and not any("gone-person" in x for x in lines)


def test_details_count_a_volunteer_who_picked_up_a_spot(monkeypatch):
    db = fresh()
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"], spots=2)
    assert db.take_offer(VOL, "wren-vale", offer_id(db, "wren-vale", "lesson")) == store.TAKE_OK
    pm = ctx_for(db, PM)
    lesson = pm.by_id["lesson"]
    listed = people.who(lesson, pm.roster, short=False)["vol"]
    assert listed == ["2 needed"]  # what the entry says
    assert ui.volunteering_words(lesson, pm, listed) == "Wren V., 1 needed"  # as Open needs counts it
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    pm.snap.mode = "real"
    assert ui.volunteering_words(lesson, pm, listed) == "1 confirmed, 1 needed"


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------
def _free_need(db: store.Store, staff_id: str, after: pd.Timestamp, dept: str = "", drafts: bool = False):
    """A staffing need in the sample the person isn't on and is free for, starting after `after` (as a
    staff member sees the schedule, or with drafts as a program manager does)."""
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(db)
    plans = plans if drafts else plans.published_only()
    merged = planning.merge(snap.events, plans, snap.staff)
    for e in merged.sort_values("start").to_dict("records"):
        if e["start"] <= after or staff_id in (e.get("staff") or []) or (dept and e["department"] != dept):
            continue
        kinds = [k for k, _ in offers.offerable(e) if k != "volunteers"]
        if kinds and offers.clash(merged, plans, staff_id, e) == "":
            return e, kinds[0]
    return None, ""


SOON = pd.Timestamp(NOW) + pd.Timedelta(hours=2)  # the pinned clock, two hours on


def _offered_on_home(monkeypatch, role: str = STAFF):
    """Home for the first staff member, with a shift they're free for offered to them: (page, store, person,
    event, kind). The whole To do list is open, so the offer is on it wherever it ranks."""
    at = run_page(monkeypatch, "home", role)
    sid = at.session_state["view_person"]
    db = _store(at)
    e, kind = _free_need(db, sid, SOON)
    assert e is not None, "the sample has an open shift this person is free for"
    db.offer_shift(PM, e["event_id"], kind, [sid])
    at.run()
    if _button(at, "-pick") is None and _button(at, "home_todo_more") is not None:
        _button(at, "home_todo_more").click().run()
    assert errors(at) == [] and _button(at, "-pick") is not None
    return at, db, sid, e, kind


def test_pick_it_up_on_home_asks_first_then_puts_the_person_on_it(monkeypatch):
    at, db, sid, e, kind = _offered_on_home(monkeypatch)
    _button(at, "-pick").click().run()
    assert errors(at) == []
    assert any("Take this shift?" in m.value for m in at.markdown)
    assert db.get("shift_offers", offer_id(db, sid, e["event_id"]))["status"] == "open"  # nothing written yet
    _button(at, "-take").click().run()
    assert errors(at) == []
    oid = offer_id(db, sid, e["event_id"])
    assert db.get("shift_offers", oid)["status"] == "taken"
    a = db.rows("assignments").iloc[-1]
    assert (a["event_id"], a["value"], a["status"]) == (e["event_id"], sid, "published")
    assert db.rows("confirmations").iloc[-1]["state"] == "confirmed"
    assert any("It's yours" in m.value or "It&#x27;s yours" in m.value for m in at.markdown)
    # The answer shows in the row's place with its time and place, never "It's yours" over "needs an instructor".
    said = " ".join(m.value for m in at.markdown if "s yours" in m.value)
    assert not any(w in said for w in offers.NEED_WORDS.values()), said
    assert _button(at, "-pick") is None  # nothing left to pick up


def test_decide_later_keeps_the_offer_and_no_thanks_clears_it(monkeypatch):
    """One plain way to pass on an offer (No thanks, right on the row) and one way to close the question
    without answering (Decide later)."""
    at, db, sid, e, kind = _offered_on_home(monkeypatch)
    oid = offer_id(db, sid, e["event_id"])
    pass_key = _button(at, "-pass").key
    assert _button(at, "-pass").label == "No thanks" and _button(at, "-later") is None
    _button(at, "-pick").click().run()
    assert any("Take this shift?" in m.value for m in at.markdown) and _button(at, "-pass") is None
    _button(at, "-later").click().run()
    assert errors(at) == []
    assert not any("Take this shift?" in m.value for m in at.markdown)
    assert db.get("shift_offers", oid)["status"] == "open" and _button(at, "-pick") is not None
    assert at.session_state["_rb_btn_names"][pass_key].startswith("No thanks: ")
    _button(at, "-pass").click().run()
    assert errors(at) == []
    assert db.get("shift_offers", oid)["status"] == "passed"
    a = db.rows("assignments")
    assert a.empty or a[(a["event_id"] == e["event_id"]) & (a["value"] == sid)].empty
    assert any("Got it: no thanks." in m.value for m in at.markdown)
    assert _button(at, "-pick") is None


def test_an_offer_on_home_opens_its_details(monkeypatch):
    at, db, sid, e, kind = _offered_on_home(monkeypatch)
    row = _button(at, "-pick").key.removesuffix("-pick")
    see = at.button(key=f"{row}-see")
    assert see.label == "Details" and at.session_state["_rb_btn_names"][see.key] == f"Details: Pick up {readiness.named_title(e)}"
    see.click().run()
    assert errors(at) == []
    assert at.session_state["_rb_dialog"]["ids"] == [e["event_id"]]


def test_a_managers_home_shows_what_they_offered_and_can_withdraw_it(monkeypatch):
    at = run_page(monkeypatch, "home", PM)
    db = _store(at)
    staff = data.load_snapshot("sample").staff
    sid = staff.loc[staff["role"] != "volunteer", "staff_id"].iloc[0]
    e, kind = _free_need(db, sid, SOON, dept="Recreation", drafts=True)
    if e is None:
        pytest.skip("No open Recreation shift in the sample")
    db.offer_shift(PM, e["event_id"], kind, [sid])
    at.run()
    assert errors(at) == []
    shown = " ".join(m.value for m in at.markdown)
    assert "Shifts you offered" in shown and "Offered to 1 person · waiting" in shown
    _button(at, "-wd").click().run()
    assert errors(at) == []
    assert set(db.rows("shift_offers")["status"]) == {"withdrawn"}
    assert "Shifts you offered" not in " ".join(m.value for m in at.markdown)


def test_who_could_cover_offers_the_need_as_its_own_kind(monkeypatch):
    at = run_page(monkeypatch, "needs", PM)
    at.selectbox(key="needs_dept").set_value("All programs").run()
    assert errors(at) == []
    n = len([b for b in at.button if b.label == "Who could cover"])
    for i in range(n):  # the first that can be offered (a draft can't; nor one nobody is free for)
        [b for b in at.button if b.label == "Who could cover"][i].click().run()
        assert errors(at) == []
        need = at.session_state["needs_cover"]
        assert need["kind"] in ("instructor", "staff") and int(need["count"]) >= 1
        if _button(at, "-go") is not None:
            break
    else:
        pytest.skip("No staffing need in the sample this week that someone is free for")
    _button(at, "-go").click().run()
    assert errors(at) == []
    row = _store(at).rows("shift_offers").iloc[-1]
    assert (row["event_id"], row["kind"], row["offered_by_role"]) == (need["event_id"], need["kind"], PM)


def test_what_one_tester_offers_the_next_one_sees(monkeypatch):
    """The demo is one shared store (store.shared_demo_store): a manager's offer, made on Open needs, is at
    the top of Home for a staff member testing in another browser."""
    pm = run_page(monkeypatch, "needs", PM)
    db = _store(pm)
    e, kind = _free_need(db, "", SOON, drafts=True)
    if e is None:
        pytest.skip("No open shift in the sample")
    pm.query_params["offer"] = e["event_id"]
    pm.run()
    go = _button(pm, "-go")
    if go is None:
        pytest.skip("No one free to offer it to in the sample")
    go.click().run()
    assert errors(pm) == []
    asked = list(db.rows("shift_offers")["staff_id"])
    assert asked and set(db.rows("shift_offers")["kind"]) == {kind}
    staff = run_page(monkeypatch, "home", STAFF)
    assert _store(staff) is db
    staff.session_state["view_person"] = asked[0]
    staff.run()
    if _button(staff, "-pick") is None and _button(staff, "home_todo_more") is not None:
        _button(staff, "home_todo_more").click().run()
    assert errors(staff) == [] and _button(staff, "-pick") is not None


def test_the_offer_link_in_details_opens_the_offer_on_open_needs(monkeypatch):
    e, kind = _free_need(store.Store.open("sample"), "", SOON, drafts=True)
    if e is None:
        pytest.skip("No open shift in the sample")
    at = run_page(monkeypatch, "needs", PM, {"offer": e["event_id"]})
    assert errors(at) == []
    need = at.session_state["needs_cover"]
    assert (need["event_id"], need["kind"]) == (e["event_id"], kind)
    assert "offer" not in at.query_params  # opened once, not again on every rerun


def test_volunteer_spots_can_be_offered_from_open_needs(monkeypatch):
    """Wave 20: each row of the Volunteers tab has its own next step; the volunteer team's is Offer it, or, for a spot
    on Urgent spots to offer above the list, that list's Approve (nothing is listed twice with a button)."""
    at = run_page(monkeypatch, "needs", VT, {"tab": "volunteers"})
    assert errors(at) == []
    if _button(at, "needs_vol_all") is not None:  # How soon opens on Today and Tomorrow: every row
        _button(at, "needs_vol_all").click().run()
        assert errors(at) == []
    go = next((b for b in at.button if str(b.key or "").startswith("needs-vol-offer-")), None)
    if go is not None:
        go.click().run()
        assert errors(at) == []
        assert at.session_state["needs_cover"]["kind"] == "volunteers"
        offer = _button(at, "-go")
        if offer is None:
            pytest.skip("No volunteer free then in the sample")
        offer.click().run()
    else:  # every booking short in these days is on Urgent spots to offer
        ok = next((b for b in at.button if str(b.key or "").endswith("-needs-ok") and not b.disabled), None)
        if ok is None:
            pytest.skip("No volunteer spot open in the sample")
        assert ok.label.startswith("Approve: offer to ")
        ok.click().run()
    assert errors(at) == []
    row = _store(at).rows("shift_offers").iloc[-1]
    assert (row["kind"], row["offered_by_role"]) == ("volunteers", VT)


def _dialog(at):
    """The pop-up that's open (an st.dialog block), searched like a page."""
    def walk(node):
        if getattr(node, "type", "") == "dialog":
            return node
        return next((hit for child in getattr(node, "children", {}).values() if (hit := walk(child)) is not None),
                    None)
    found = walk(at._tree)
    assert found is not None, "no pop-up is open"
    return found


def _free_names(dialog) -> set[str]:
    """Who the pop-up lists as free then, whether it draws them as a table (its Name column) or as one row
    per person (each row's title is the name, then the level if there is one)."""
    names = {str(n) for df in dialog.dataframe if "Name" in df.value.columns for n in df.value["Name"]}
    for m in dialog.markdown:
        for title in re.findall(r"<div class='rb-todo-title'>(.*?)</div>", m.value):
            names.add(html.unescape(title).split(" · ")[0])
    return names


def _the_sample_decline():
    """The sample's one "can't make it": (event id, the person, the kind of need it leaves, the shift)."""
    plans = planning.Plans.from_store(store.Store.open("sample"))
    gone = planning.declines(plans).iloc[0]
    snap = data.load_snapshot("sample")
    merged = planning.merge(snap.events, plans.published_only(), snap.staff).set_index("event_id")
    ev = merged.loc[gone["event_id"]].to_dict() | {"event_id": gone["event_id"]}
    [kind] = [k for k, _ in offers.offerable(ev) if k != "volunteers"]
    return str(gone["event_id"]), str(gone["staff_id"]), kind, ev


def test_find_someone_on_home_starts_from_what_is_open_now(monkeypatch):
    """"Find someone" for a shift someone can't make opens the Assign pop-up over Home on that shift
    (views/fill.py), worked out afresh; Open needs' ?offer= still lists who is free now (never the person who
    can't make it), rather than a list made earlier."""
    eid, sid, kind, ev = _the_sample_decline()
    at = run_page(monkeypatch, "home", PM, {"programs": C.DEPARTMENT_CALENDARS[ev["department"]]})
    if _button(at, "home_todo_more") is not None:
        _button(at, "home_todo_more").click().run()
    assert errors(at) == []
    finds = [b for b in at.button if str(b.key).endswith("-find") and b.label == "Find someone"]
    assert finds
    for b in finds:
        b.click().run()
        assert errors(at) == []
        if (at.session_state["_rb_assign"] or {}).get("event_id") == eid:
            break
    asked = at.session_state["_rb_assign"]
    assert (asked["event_id"], asked["page"]) == (eid, "home")
    assert [str(d.proto.dialog.title) for d in at.get("dialog")] == ["Fill this booking"]
    needs_page = run_page(monkeypatch, "needs", PM, {"offer": eid})
    assert errors(needs_page) == []
    need = needs_page.session_state["needs_cover"]
    assert (need["event_id"], need["kind"]) == (eid, kind)
    name = data.load_snapshot("sample").staff.set_index("staff_id").loc[sid, "name"]
    free = _free_names(_dialog(needs_page))   # who is free then (other tabs list the day's)
    assert free and name not in free


def test_back_on_a_shift_from_my_schedule_closes_its_offers(monkeypatch):
    """Offered while it was open, then the person who'd said they can't make it says they can after all:
    the offers close ("Filled another way"), so nobody is left with a Pick it up for it."""
    from .test_pages import open_as
    eid, sid, kind, ev = _the_sample_decline()
    staff = data.load_snapshot("sample").staff
    other = next(s for s in staff.loc[staff["role"] != "volunteer", "staff_id"] if s != sid)
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    db = _store(at)
    db.offer_shift(PM, eid, kind, [other])
    at.run()
    back = _button(at, "-back")
    assert back is not None and back.label == "I can make it after all"
    back.click().run()
    assert errors(at) == []
    assert planning.answer_for(planning.Plans.from_store(db), eid, sid) == "confirmed"
    assert set(db.rows("shift_offers")["status"]) == {store.OFFER_FILLED}


def test_find_someone_opens_open_needs_only_for_a_shift_it_can_offer():
    """Home's "Find someone" opens Open needs on the shift (worked out afresh) when it can be offered from
    there. A draft, which only planners see, stays on Assignments; so does a shift no longer in the schedule."""
    from roundup.views import home
    db = fresh()
    evs = events(
        ev("AR - Open Group", start="2026-12-18 09:00", end="2026-12-18 11:00", notes="NOT STAFFED", event_id="open"),
        ev("AR - Draft Group", start="2026-12-18 13:00", end="2026-12-18 15:00", notes="NOT STAFFED",
           event_id="draft", status="draft"))
    pm = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    assert home.can_offer_now(pm, "open")
    assert not home.can_offer_now(pm, "draft") and not home.can_offer_now(pm, "gone")
    assert home.can_offer_now(context(db, "Leadership", evs=evs, staff=crew()), "open")  # it may offer it too
    assert not home.can_offer_now(context(db, "Lodge & operations", evs=evs, staff=crew()), "open")


def test_find_someone_never_opens_the_volunteer_offer():
    """Two staff on a group that's also short of volunteers, and one can't make it: the other is still on it,
    so only volunteer spots are open and nobody is to be found for it (avail.cover: no "Find someone else"), and
    "Offer to volunteers" has nobody to assign. With nobody left on it, "Find someone else" is back, about a
    person (the Assignments page, ?event=), and the group needs an instructor first: that one opens Open needs."""
    from roundup.views import home
    db = fresh()
    evs = events(ev("AR - Pair Group", start="2026-12-18 09:00", end="2026-12-18 11:00",
                    staff=["pat-ember", "sky-larch"], notes="Volunteers: 2 needed", event_id="pair"))
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "pair", store.DECLINED)
    pm = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    assert offers.offerable(pm.by_id["pair"]) == [("volunteers", 2)]
    assert not [t for t in todo.items(pm, now=NOW) if t.key.startswith("declined-")]
    assert not home.can_offer_now(pm, "pair")
    # With nobody left on it, the group needs an instructor first: that one opens Open needs.
    db.confirm_shift(STAFF, "sky-larch", "sky-larch", "pair", store.DECLINED)
    pm = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    assert offers.offerable(pm.by_id["pair"]) == [("instructor", 1), ("volunteers", 2)]
    found = [t for t in todo.items(pm, now=NOW) if t.key.startswith("declined-")]
    assert found and {(t.title, t.action, t.page, tuple(t.params.items())) for t in found} == {
        ("Find someone else for Archery · Pair Group", "assign", "assign", (("event", "pair"),))}
    assert home.can_offer_now(pm, "pair")


# ---------------------------------------------------------------------------
# Picking it up waits on nobody: the re-checks inside the store's lock read what was loaded before it
# ---------------------------------------------------------------------------
class _Watched:
    """A store's lock that says how deep it is held (these tests run in one thread)."""

    def __init__(self, lock):
        self.lock, self.held = lock, 0

    def __enter__(self):
        self.lock.acquire()
        self.held += 1
        return self

    def __exit__(self, *exc):
        self.held -= 1
        self.lock.release()


def _watched_take(monkeypatch, db: store.Store) -> tuple[list, list]:
    """views/offer._take on `db`, with a day of other people's lessons around shifts() (as a real schedule has):
    what it loads and merges, and whether the store's lock is held then; and what it says."""
    from types import SimpleNamespace
    others = [ev(f"AR - Group {i}", start=f"2026-12-{10 + i % 9} 09:00", end=f"2026-12-{10 + i % 9} 11:00",
                 staff=[f"guide-{i}"], event_id=f"g{i}") for i in range(60)]
    day = events(*shifts().to_dict("records"), *others)
    lock = db._lock = _Watched(db._lock)
    calls, said = [], []
    merge = planning.merge
    monkeypatch.setattr(ui, "load", lambda mode: calls.append(("load", lock.held, [])) or (
        SimpleNamespace(events=day, staff=crew()), None, None))
    monkeypatch.setattr(ui, "load_planned", lambda *a, **k: pytest.fail("the whole planned schedule was loaded"))
    monkeypatch.setattr(planning, "merge", lambda evs, *a, **k: calls.append(
        ("merge", lock.held, sorted(evs["event_id"]))) or merge(evs, *a, **k))
    monkeypatch.setattr(offer_view, "st", SimpleNamespace(session_state={}))
    monkeypatch.setattr(offer_view, "_say", lambda ok, msg, spot=None: said.append((ok, msg)))
    return calls, said


def test_picking_it_up_loads_nothing_while_every_other_writer_waits(monkeypatch):
    """store.take_offer re-checks inside the store's lock, where every other writer waits. The schedule is loaded
    and laid over before it (views/offer.schedule_now); with nothing written since, nothing more is read inside
    it than the plans' fingerprint."""
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    calls, said = _watched_take(monkeypatch, db)
    offer_view._take(db, STAFF, "sky-larch", offer_id(db, "sky-larch", "open"), "AR - Open Group", "Sky L.",
                     "sample", "open")
    assert said == [(True, "It's yours: AR - Open Group. It's on your schedule, confirmed.")]
    assert [c for c in calls if c[1]] == []  # nothing loaded or merged inside the lock
    first = next(c for c in calls if c[0] == "merge")
    assert first[2] == ["lesson", "open"]  # before it: the shift and Sky's own bookings, not the whole day


def test_a_write_landing_before_the_pick_up_is_seen_on_the_persons_own_rows(monkeypatch):
    """A program manager publishes between the pick-up's load and its lock: Ash, asked to take the open group, was
    just put on Pat's group at the same time. The re-check inside the lock sees it, laying the new plans over only
    the shift and the bookings they put Ash on (never the whole schedule), and nothing is written."""
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["ash-cedar"])
    oid = offer_id(db, "ash-cedar", "open")
    calls, said = _watched_take(monkeypatch, db)
    take = db.take_offer

    def after_a_write(*args, **kwargs):
        db.add("assignments", PM, "Ash on Pat's group", event_id="pat", kind="staff", value="ash-cedar",
               status="published", created_by_role=PM)
        return take(*args, **kwargs)

    monkeypatch.setattr(db, "take_offer", after_a_write)
    offer_view._take(db, STAFF, "ash-cedar", oid, "AR - Open Group", "Ash C.", "sample", "open")
    assert said == [(False, "You can't take AR - Open Group: you're on AR - Pat Group then (10:00 AM–12:00 PM). "
                            "Nothing was changed, and the offer stays open.")]
    assert db.get("shift_offers", oid)["status"] == store.OFFER_OPEN
    assert [c for c in calls if c[1]] == [("merge", 1, ["open", "pat"])]  # one, inside: the shift and Pat's group
