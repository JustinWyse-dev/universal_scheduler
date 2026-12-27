"""A staff member's and a volunteer's Home (views/my_day.py, views/volunteer_day.py; owner answers 1 and 3, Dec 22,
2026): a staff member opens on Now and next, then To do, and sees who else in their program is working and the
manager on duty; a volunteer opens on the spots the volunteer team asked them to pick up, then Your next shift.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder, and the
clock is pinned. Sample people are never named here: the sample is searched for what a test needs."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from roundup import data, offers, people, planning, privacy, rules, store, ui
from roundup import config as C
from roundup.sources import equestrian
from roundup.store import Store
from roundup.views import my_day, volunteer_day

from .conftest import ev, events
from .test_home import _merged, _store
from .test_pages import errors, open_as
from .test_polish_home import _block, _texts
from .test_signoff import _volunteer_spot

STAFF, VOL, VT, PM = "Staff member", "Volunteer", "Volunteer team", "Program manager"
TODAY = date(2026, 12, 16)                 # a Wednesday in the sample's weeks
NOON = datetime(2026, 12, 16, 12, 0)
MORNING = datetime(2026, 12, 16, 7, 0)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: MORNING)


def _at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(data, "mountain_now", lambda: when)


def _words(at) -> str:
    return html.unescape(" ".join([str(m.value) for m in at.markdown] + [b.label for b in at.button])).replace(
        ui.NBSP, " ")


def _order(at, *needles: str) -> list[int]:
    """Where each needle first shows among the page's markdown, in the order drawn (-1: not at all)."""
    texts = [html.unescape(str(m.value)).replace(ui.NBSP, " ") for m in at.markdown]
    return [next((n for n, t in enumerate(texts) if x in t), -1) for x in needles]


# ---------------------------------------------------------------------------
# (a) Now and next (pure)
# ---------------------------------------------------------------------------
def _day() -> pd.DataFrame:
    return events(
        ev("Morning lesson", "2026-12-16 09:00", "2026-12-16 11:45", event_id="a", staff=["s1"]),
        ev("Afternoon lesson", "2026-12-16 12:45", "2026-12-16 14:00", event_id="b", staff=["s1"]),
        ev("Someone else's", "2026-12-16 10:00", "2026-12-16 11:00", event_id="c", staff=["s2"]),
        ev("Time off", "2026-12-16 15:00", "2026-12-16 16:00", event_id="d", staff=["s1"], event_type="time off"),
        ev("Tomorrow", "2026-12-17 09:00", "2026-12-17 10:00", event_id="e", staff=["s1"]),
    )


def test_now_and_next_under_way_with_a_next_one():
    found = my_day.now_and_next(_day(), "s1", datetime(2026, 12, 16, 10, 0))
    assert found["now"]["event_id"] == "a" and found["next"]["event_id"] == "b" and found["free_until"] is None


def test_now_and_next_between_bookings_says_free_until_the_next():
    found = my_day.now_and_next(_day(), "s1", datetime(2026, 12, 16, 12, 0))
    assert found["now"] is None and found["next"]["event_id"] == "b"
    assert found["free_until"] == pd.Timestamp("2026-12-16 12:45")


def test_now_and_next_before_the_first_one_is_only_next():
    found = my_day.now_and_next(_day(), "s1", datetime(2026, 12, 16, 7, 0))
    assert found["now"] is None and found["next"]["event_id"] == "a" and found["free_until"] is None


def test_now_and_next_nothing_more_today_and_nothing_today():
    last = my_day.now_and_next(_day(), "s1", datetime(2026, 12, 16, 13, 0))
    assert last["now"]["event_id"] == "b" and last["next"] is None  # time off never counts as next
    over = my_day.now_and_next(_day(), "s1", datetime(2026, 12, 16, 17, 0))
    assert over == {"now": None, "next": None, "free_until": None}
    none = my_day.now_and_next(_day(), "s2", datetime(2026, 12, 18, 9, 0))
    assert none == {"now": None, "next": None, "free_until": None}


def test_who_is_with_them_names_staff_and_counts_volunteers():
    assert my_day.with_words(["Pat E.", "Sam R."], 0, True) == "With Pat E. and Sam R."
    assert my_day.with_words(["Pat E."], 2, True) == "With Pat E. and 2 volunteers"
    assert my_day.with_words(["Pat E."], 2, False) == "With 3 others"
    assert my_day.with_words([], 1, False) == "With 1 other"
    assert my_day.with_words([], 0, True) == ""


# ---------------------------------------------------------------------------
# (b) A staff member's Home
# ---------------------------------------------------------------------------
def _staff_day(snap, day: date, *, after: pd.Timestamp | None = None, dept: str = "",
               colleague: bool = True) -> str | None:
    """A sample staff member (department `dept`, or any) with a timed booking on `day` (ending after `after`), and,
    with `colleague`, someone else of their department working that day."""
    staff = snap.staff[snap.staff["role"] != "volunteer"].sort_values("name")
    if dept:
        staff = staff[staff["department"] == dept]
    act = rules.active(ui.on_day(snap.events, day))
    act = act[~act["all_day"].astype(bool) & (act["event_type"] != "time off")]
    from roundup import assistant
    working = set(assistant.working(snap.events, snap.staff, day))
    depts = dict(zip(snap.staff["staff_id"], snap.staff["department"]))
    for sid, d in zip(staff["staff_id"], staff["department"]):
        mine = act[planning.on_mask(act, sid)]
        if after is not None:
            mine = mine[mine["end"] > after]
        if mine.empty:
            continue
        if colleague and not any(depts.get(o) == d for o in working - {sid}):
            continue
        return sid
    return None


def test_a_staff_members_home_opens_on_now_and_next_then_to_do(monkeypatch, sample_snapshot):
    _at(monkeypatch, NOON)
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    sid = _staff_day(snap, TODAY, after=pd.Timestamp(NOON))
    assert sid, "the sample has a staff member working this afternoon with a colleague"
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    shown = _words(at)
    assert "Now, until " in shown or "Next, " in shown
    card, todo_head = _order(at, "Now, until " if "Now, until " in shown else "Next, ", ">To do</h2>")
    assert card >= 0 and (todo_head == -1 or card < todo_head)  # the card comes first
    assert _block(at, my_day.NOW_BOX) is not None
    # Each booking's words open Details.
    [first] = [b for b in at.button if str(b.key or "").startswith(my_day.NOW_KEY)][:1]
    first.click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"]
    # Who else in their department is working today, by name.
    dept = str(snap.staff.set_index("staff_id").loc[sid, "department"])
    assert f"Working in {dept} today: " in _words(at)


def test_with_the_coworkers_setting_off_they_are_counted(monkeypatch, sample_snapshot):
    _at(monkeypatch, NOON)
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    sid = _staff_day(snap, TODAY, after=pd.Timestamp(NOON))
    assert sid
    monkeypatch.setattr(privacy, "shows", lambda *_: False)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    shown = _words(at)
    dept = str(snap.staff.set_index("staff_id").loc[sid, "department"])
    assert f"working in {dept} today" in shown and f"Working in {dept} today:" not in shown
    assert "others working" in shown or "other working" in shown


def test_no_card_on_another_day_or_once_the_days_bookings_are_over(monkeypatch, sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    sid = _staff_day(snap, TODAY, colleague=False)
    assert sid
    _at(monkeypatch, datetime(2026, 12, 16, 23, 30))  # every booking today is over
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == [] and _block(at, my_day.NOW_BOX) is None
    _at(monkeypatch, NOON)
    at = open_as(monkeypatch, "home", STAFF, {"day": (TODAY + timedelta(days=1)).isoformat()}, view_person=sid)
    assert errors(at) == [] and _block(at, my_day.NOW_BOX) is None


def _mod_days(snap) -> tuple[date | None, date | None]:
    """(a day with a center manager on duty, a day with the Equestrian session sheet's), in the sample's weeks."""
    mod = snap.events[snap.events["event_type"] == "MOD"]
    sheet = mod["source"] == equestrian.SOURCE
    days = lambda rows: sorted({pd.Timestamp(s).date() for s in rows["start"]})
    center = [d for d in days(mod[~sheet]) if d >= date(2026, 12, 7)]
    eq = [d for d in days(mod[sheet]) if d >= date(2026, 12, 7)]
    return (center[0] if center else None), (eq[0] if eq else None)


def test_the_manager_on_duty_shows_on_a_day_with_one(monkeypatch, sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    center, _ = _mod_days(snap)
    assert center, "the sample has a center manager on duty"
    sid = _staff_day(snap, center, colleague=False)
    assert sid
    at = open_as(monkeypatch, "home", STAFF, {"day": center.isoformat()}, view_person=sid)
    assert errors(at) == []
    assert "Manager on duty: " in _words(at)


def test_only_equestrian_staff_see_the_session_sheets_manager_on_duty(monkeypatch, sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    _, eq_day = _mod_days(snap)
    assert eq_day, "the sample's session sheet has a manager on duty"
    rider = _staff_day(snap, eq_day, dept=equestrian.DEPARTMENT, colleague=False)
    rec = _staff_day(snap, eq_day, dept="Recreation", colleague=False)
    assert rider and rec
    at = open_as(monkeypatch, "home", STAFF, {"day": eq_day.isoformat()}, view_person=rider)
    assert errors(at) == [] and "Equestrian manager on duty: " in _words(at)
    at = open_as(monkeypatch, "home", STAFF, {"day": eq_day.isoformat()}, view_person=rec)
    shown = _words(at)
    assert errors(at) == [] and "Equestrian manager on duty" not in shown
    # Never folded into the center's line either.
    _, sheet = my_day.managers_on_duty(snap.events, eq_day)
    assert sheet and not any(f"Manager on duty: {n}" in shown for n in sheet)


def test_the_lines_under_the_day_never_name_a_volunteer_or_someone_on_time_off(sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    from .test_home import _person
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "name"])
    for day in (TODAY, TODAY + timedelta(days=1)):
        sid = _staff_day(snap, day)
        if not sid:
            continue
        ctx = _person(snap, plans, STAFF, sid)
        dept = my_day.department_of(ctx, sid)
        names = my_day.coworkers(ctx, day, dept, sid)
        assert names and not set(names) & {people.short_name(v) for v in vols}
        off = {people.short_name(ctx.staff_name(s)) for s in my_day._off(ctx, day)}
        assert not set(names) & off


# ---------------------------------------------------------------------------
# (c) A volunteer's Home: the spots the volunteer team asks them to pick up, first
# ---------------------------------------------------------------------------
def _spot(sample_snapshot):
    e, vol = _volunteer_spot(sample_snapshot)
    if e is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    return str(e["event_id"]), vol


def test_a_spot_the_volunteer_team_offers_comes_first_and_pick_it_up_puts_them_on_it(monkeypatch, sample_snapshot):
    eid, vol = _spot(sample_snapshot)
    at = open_as(monkeypatch, "home", VOL, view_volunteer=vol)
    assert errors(at) == []
    assert "Spots that need you" not in _words(at)
    db = _store(at)
    db.offer_shift(VT, eid, "volunteers", [vol])
    at.run()
    assert errors(at) == []
    spots = _block(at, volunteer_day.SPOTS_BOX)
    assert spots is not None
    inside = _texts(spots).replace(ui.NBSP, " ")
    assert "Spots that need you" in inside and "Urgent" in inside and "The volunteer team asks" in inside
    first, todo_head = _order(at, "Spots that need you", ">To do</h2>")
    assert todo_head == -1 or first < todo_head
    todo_list = _block(at, "home_todo_list")
    assert todo_list is None or "Pick up " not in _texts(todo_list)  # not listed twice
    [pick] = [b for b in at.button if str(b.key or "").endswith("-pick")]
    assert pick.label == "Pick it up"
    pick.click().run()
    [take] = [b for b in at.button if str(b.key or "").endswith("-take")]
    take.click().run()
    assert errors(at) == []
    offer = db.rows("shift_offers").iloc[-1]
    assert offer["status"] == "taken"
    said = _texts(_block(at, volunteer_day.SPOTS_BOX)).replace(ui.NBSP, " ")
    assert "yours" in said  # what it did, in the row's place


def test_a_program_managers_ask_shows_the_volunteer_nothing(monkeypatch, sample_snapshot):
    eid, vol = _spot(sample_snapshot)
    at = open_as(monkeypatch, "home", VOL, view_volunteer=vol)
    db = _store(at)
    db.ask_to_offer(PM, eid, "volunteers", 1)
    at.run()
    assert errors(at) == []
    assert _block(at, volunteer_day.SPOTS_BOX) is None and "Spots that need you" not in _words(at)
    assert not [b for b in at.button if str(b.key or "").endswith("-pick")]


# ---------------------------------------------------------------------------
# (d) Your next shift
# ---------------------------------------------------------------------------
def test_your_next_shift_names_who_leads_and_counts_the_other_volunteers(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    vols = snap.staff.loc[snap.staff["role"] == "volunteer"].sort_values("name")
    vol_ids = set(vols["staff_id"])
    act = rules.active(snap.events)
    act = act[(act["start"] >= pd.Timestamp(MORNING)) & (act["event_type"] != "time off")]
    pick = None
    for sid in vols["staff_id"]:
        mine = act[planning.on_mask(act, sid)].sort_values("start")
        if mine.empty:
            continue
        nxt = mine.iloc[0].to_dict()
        leads = [s for s in nxt["staff"] if s not in vol_ids]
        if leads:
            pick = sid, nxt
            break
    assert pick, "a sample volunteer has a shift coming that staff lead"
    sid, nxt = pick
    at = open_as(monkeypatch, "home", VOL, view_volunteer=sid)
    assert errors(at) == []
    # Another volunteer picks up a spot on the same booking (through the volunteer team), so it has one to count.
    db = _store(at)
    published = planning.Plans.from_store(db).published_only()
    free = offers.free_volunteers(rules.active(planning.merge(sample_snapshot.events, published, snap.staff)),
                                  snap.staff, nxt["start"], nxt["end"], published)
    others = sorted(v for v in free if v != sid and not planning.on_it(nxt, v))
    assert others, "another volunteer is free for that shift"
    db.offer_shift(VT, nxt["event_id"], "volunteers", [others[0]])
    oid = int(db.rows("shift_offers").iloc[-1]["id"])
    assert db.take_offer(VOL, others[0], oid) == store.TAKE_OK
    at.run()
    assert errors(at) == []
    card = _block(at, volunteer_day.NEXT_BOX)
    assert card is not None
    text = html.unescape(_texts(card)).replace(ui.NBSP, " ")
    assert "Your next shift" in text and "Who's leading it: " in text
    names = dict(zip(snap.staff["staff_id"], snap.staff["name"]))
    for v in vol_ids:  # never a volunteer's name, their own or anyone's
        assert people.short_name(names[v]) not in text
    assert re.search(r"You're one of \d+ volunteers", text)  # counted, never named
    first, todo_head = _order(at, "Your next shift", ">To do</h2>")
    assert todo_head == -1 or first < todo_head


def test_the_next_shifts_words():
    today = date(2026, 12, 16)
    assert volunteer_day.when_words("2026-12-16 09:00", today) == "Today, 9:00 AM"
    assert volunteer_day.when_words("2026-12-17 09:00", today) == "Tomorrow, 9:00 AM"
    assert volunteer_day.when_words("2026-12-19 09:00", today) == "Saturday, 9:00 AM"
    assert volunteer_day.when_words("2026-12-31 09:00", today) == "Thu Dec 31, 9:00 AM"
    assert volunteer_day.lead_words(["Pat E.", "Sky L."]) == "Who's leading it: Pat E. and Sky L."
    assert volunteer_day.lead_words([]) == ""
    assert volunteer_day.one_of_words(2) == "You're one of 3 volunteers"
    assert volunteer_day.one_of_words(0) == "You're the only volunteer"
    assert volunteer_day.crew_words(["Pat E."], 2) == "Who's leading it: Pat E. \u00b7 You're one of 3 volunteers"
    assert volunteer_day.program_of({"department": "Ski & Snowboard"}) == "Ski & Snowboard"
