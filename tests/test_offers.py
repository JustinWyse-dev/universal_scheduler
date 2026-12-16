"""Open shifts offered to people (roundup/offers.py; store.Store.offer_shift, take_offer, pass_offer and
withdraw_offer; "Pick it up" on Home and "Offer" on Open needs). Invented data only; the pages run in
sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, offers, planning, store, todo
from roundup.store import NotAllowed, NotFree

from .conftest import ev, events, person, staff_df
from .test_pages import errors, run_page
from .test_todo import NOW, PM, STAFF, VOL, _button, _store, context, fresh

VT = "Volunteer team"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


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
    assert (pick.title, pick.action, pick.icon) == ("Pick up AR - Open Group", "offer", "add")
    assert pick.detail.endswith("· needs someone on it") and pick.offer_id == offer_id(db, "sky-larch", "open")
    # The manager's view: offered, waiting.
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert b["state"] == "open" and offers.status_words(b, str) == "Offered to 3 people · waiting"


def test_only_planners_offer_shifts_and_the_volunteer_team_only_volunteer_spots():
    for role in (PM,):
        assert all(store.can_offer(role, k) for k in store.OFFER_KINDS)
    assert [k for k in store.OFFER_KINDS if store.can_offer(VT, k)] == ["volunteers"]
    for role in (STAFF, VOL, "Leadership", "Lodge & operations"):
        assert not any(store.can_offer(role, k) for k in store.OFFER_KINDS), role
    db = fresh()
    for role in (STAFF, VOL, "Leadership"):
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
    assert db.take_offer(STAFF, "sky-larch", sky, summary="Sky L. picked up: AR - Open Group") is True
    # Sky is on it, published (as the Assign page would) and confirmed.
    a = db.rows("assignments").iloc[-1]
    assert (a["event_id"], a["kind"], a["value"], a["status"], a["created_by_role"]) == (
        "open", "staff", "sky-larch", "published", STAFF)
    c = db.rows("confirmations").iloc[-1]
    assert (c["event_id"], c["staff_id"], c["state"]) == ("open", "sky-larch", "confirmed")
    assert db.get("shift_offers", sky)["status"] == "taken" and db.get("shift_offers", ash)["status"] == "gone"
    assert "taken" in list(db.rows("audit_log")["action"])
    # Too late for Ash: told it's taken, and nothing is written.
    assert db.take_offer(STAFF, "ash-cedar", ash) is False
    assert len(db.rows("assignments")) == 1
    [gone] = picks(db, STAFF, "ash-cedar")
    assert (gone.title, gone.info, gone.action) == ("Taken: AR - Open Group", True, "details")
    assert gone.detail.endswith("someone else picked it up first")
    assert picks(db, STAFF, "sky-larch") == []  # Sky is on it now: nothing to pick up
    # The group is staffed everywhere now; the manager sees who took it.
    pm = ctx_for(db, PM)
    assert offers.offerable(pm.by_id["open"]) == [] and "sky-larch" in pm.by_id["open"]["staff"]
    [b] = offers.batches(pm.plans)
    assert b["state"] == "taken" and offers.status_words(b, lambda s: pm.staff_name(s)) == "Taken by Sky Larch"
    assert not any(t.title == "Find an instructor for AR - Open Group" for t in todo.items(pm, now=NOW))


def test_filled_another_way_shows_as_taken_too():
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    db.add("assignments", PM, "Ash on the open group", event_id="open", kind="staff", value="ash-cedar",
           status="published", created_by_role=PM)
    [t] = picks(db, STAFF, "sky-larch")
    assert t.title == "Taken: AR - Open Group" and t.info


def test_not_now_clears_it_and_the_manager_can_withdraw_the_rest():
    db = fresh()
    batch = db.offer_shift(PM, "open", "staff", ["sky-larch", "ash-cedar"])
    sky, ash = offer_id(db, "sky-larch", "open"), offer_id(db, "ash-cedar", "open")
    with pytest.raises(NotAllowed):
        db.pass_offer(STAFF, "ash-cedar", sky)
    db.pass_offer(STAFF, "sky-larch", sky)
    assert db.get("shift_offers", sky)["status"] == "passed"
    assert picks(db, STAFF, "sky-larch") == []
    assert [t.title for t in picks(db, STAFF, "ash-cedar")] == ["Pick up AR - Open Group"]
    [b] = offers.batches(ctx_for(db, PM).plans)
    assert offers.status_words(b, str) == "Offered to 2 people · waiting · 1 said not now"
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
    assert t.title == "Pick up AR - Pat Group" and t.detail.endswith("· needs an instructor")
    # Saved as the wrong kind ("staff"), the person asked would see it as taken: the kind matters.
    assert offers.still_needed(group, "staff") == 0 and offers.still_needed(group, "instructor") == 1
    assert db.take_offer(STAFF, "ash-cedar", t.offer_id)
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
    assert t.title == "Pick up HR - Sample Lesson" and t.detail.endswith("· needs a volunteer")
    assert db.take_offer(VOL, "wren-vale", t.offer_id)
    # One spot left: Rue can still pick it up; the lesson needs one more volunteer.
    assert offers.offerable(ctx_for(db, PM).by_id["lesson"]) == [("volunteers", 1)]
    [t] = picks(db, VOL, "rue-aster")
    assert t.action == "offer"
    assert db.take_offer(VOL, "rue-aster", t.offer_id)
    lesson = ctx_for(db, PM).by_id["lesson"]
    assert offers.offerable(lesson) == [] and lesson["staff"] == ["sky-larch", "wren-vale", "rue-aster"]
    assert set(db.rows("shift_offers")["status"]) == {"taken"}
    # A volunteer busy then isn't offered it.
    later = events(ev("HR - Other Lesson", start="2026-12-19 10:30", end="2026-12-19 11:30", event_type="session",
                      staff=["rue-aster"], event_id="other"), *shifts().to_dict("records"))
    plain = later.set_index("event_id").loc["lesson"].to_dict() | {"event_id": "lesson"}
    assert offers.free_volunteers(later, crew(), plain["start"], plain["end"]) == ["wren-vale"]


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


def test_pick_it_up_on_home_asks_first_then_puts_the_person_on_it(monkeypatch):
    at = run_page(monkeypatch, "home", STAFF)
    sid = at.session_state["view_person"]
    db = _store(at)
    e, kind = _free_need(db, sid, pd.Timestamp.now() + pd.Timedelta(hours=2))
    if e is None:
        pytest.skip("No open shift in the sample this person is free for")
    db.offer_shift(PM, e["event_id"], kind, [sid])
    at.run()
    pick = _button(at, "-pick")
    if pick is None and _button(at, "home_todo_more") is not None:
        _button(at, "home_todo_more").click().run()
        pick = _button(at, "-pick")
    assert errors(at) == [] and pick is not None
    pick.click().run()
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
    assert _button(at, "-pick") is None  # nothing left to pick up


def test_not_now_on_home_clears_it(monkeypatch):
    at = run_page(monkeypatch, "home", STAFF)
    sid = at.session_state["view_person"]
    db = _store(at)
    e, kind = _free_need(db, sid, pd.Timestamp.now() + pd.Timedelta(hours=2))
    if e is None:
        pytest.skip("No open shift in the sample this person is free for")
    db.offer_shift(PM, e["event_id"], kind, [sid])
    at.run()
    if _button(at, "-pick") is None and _button(at, "home_todo_more") is not None:
        _button(at, "home_todo_more").click().run()
    _button(at, "-pick").click().run()
    _button(at, "-pass").click().run()
    assert errors(at) == []
    assert db.get("shift_offers", offer_id(db, sid, e["event_id"]))["status"] == "passed"
    a = db.rows("assignments")
    assert a.empty or a[(a["event_id"] == e["event_id"]) & (a["value"] == sid)].empty
    assert any("not now" in m.value for m in at.markdown)
    assert _button(at, "-pick") is None


def test_a_managers_home_shows_what_they_offered_and_can_withdraw_it(monkeypatch):
    at = run_page(monkeypatch, "home", PM)
    db = _store(at)
    staff = data.load_snapshot("sample").staff
    sid = staff.loc[staff["role"] != "volunteer", "staff_id"].iloc[0]
    e, kind = _free_need(db, sid, pd.Timestamp.now() + pd.Timedelta(hours=2), dept="Recreation", drafts=True)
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
    e, kind = _free_need(db, "", pd.Timestamp.now() + pd.Timedelta(hours=2), drafts=True)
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
    e, kind = _free_need(store.Store.open("sample"), "", pd.Timestamp.now() + pd.Timedelta(hours=2), drafts=True)
    if e is None:
        pytest.skip("No open shift in the sample")
    at = run_page(monkeypatch, "needs", PM, {"offer": e["event_id"]})
    assert errors(at) == []
    need = at.session_state["needs_cover"]
    assert (need["event_id"], need["kind"]) == (e["event_id"], kind)
    assert "offer" not in at.query_params  # opened once, not again on every rerun


def test_volunteer_spots_can_be_offered_from_open_needs(monkeypatch):
    at = run_page(monkeypatch, "needs", VT)
    assert errors(at) == []
    go = _button(at, "needs_vol_go")
    if go is None:
        pytest.skip("No volunteer spot open in the sample")
    go.click().run()
    assert errors(at) == []
    assert at.session_state["needs_cover"]["kind"] == "volunteers"
    offer = _button(at, "-go")
    if offer is None:
        pytest.skip("No volunteer free then in the sample")
    offer.click().run()
    assert errors(at) == []
    row = _store(at).rows("shift_offers").iloc[-1]
    assert (row["kind"], row["offered_by_role"]) == ("volunteers", VT)
