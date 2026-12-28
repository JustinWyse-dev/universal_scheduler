"""A staff member's and a volunteer's Home, round 2 (Wave 13, my-day; roundup/myday.py, views/my_day.py,
views/volunteer_day.py): a staff member's day in rows with its free gaps and a now line, Confirm on the booking
itself, the week's hours a button a day with Confirm all, shifts they could take, To do without what the page
shows; a volunteer's shift card first on a shift day, with Confirm and Add to my calendar.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder, and the
clock is pinned. Sample people are never named here: the sample is searched for what a test needs."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import assistant, data, myday, planning, rules, ui
from roundup import config as C
from roundup.store import Store
from roundup.views import answer, my_day, my_schedule, volunteer_day

from .conftest import ev, events
from .test_home import _merged, _person, _store
from .test_pages import errors, open_as
from .test_polish_home import _blocks, _texts

STAFF, VOL, VT = "Staff member", "Volunteer", "Volunteer team"
TODAY = date(2026, 12, 16)                  # a Wednesday in the sample's weeks
MORNING = datetime(2026, 12, 16, 7, 0)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: MORNING)


def _at(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(data, "mountain_now", lambda: when)


def _plain(text: str) -> str:
    return html.unescape(str(text)).replace(ui.NBSP, " ").replace("\u2060", "")


def _words(at) -> str:
    return _plain(" ".join([str(m.value) for m in at.markdown] + [b.label for b in at.button]))


def _keys(at) -> list[str]:
    """Every block's key, in the order the page draws them."""
    return [str(getattr(b, "key", "") or "") for b in _blocks(at.main)]


def _first(keys: list[str], prefix: str) -> int:
    return next((n for n, k in enumerate(keys) if k.startswith(prefix)), -1)


def _button(at, key: str):
    return next((b for b in at.button if b.key == key), None)


# ---------------------------------------------------------------------------
# (a) The day's rows (pure)
# ---------------------------------------------------------------------------
def _shift():
    return events(ev("Recreation support", "2026-12-16 08:00", "2026-12-16 14:30", event_id="sh", staff=["s1"],
                     event_type="staff shift"))


def test_a_shift_with_two_bookings_and_an_hour_between_gives_a_free_row():
    books = events(ev("Morning lesson", "2026-12-16 09:00", "2026-12-16 11:45", event_id="a", staff=["s1"]),
                   ev("Afternoon lesson", "2026-12-16 12:45", "2026-12-16 14:00", event_id="b", staff=["s1"]))
    rows = myday.day_rows(books, _shift(), [], TODAY)
    assert [r["kind"] for r in rows] == ["shift", "booking", "free", "booking"]
    assert rows[0]["words"] == "On shift 8:00 AM–2:30 PM · Recreation support"
    assert rows[2]["words"] == "Free 11:45 AM–12:45 PM"
    assert [r["event"]["event_id"] for r in rows if r["kind"] == "booking"] == ["a", "b"]


def test_a_short_gap_is_no_free_row_and_the_now_row_sits_where_now_falls():
    books = events(ev("Morning lesson", "2026-12-16 09:00", "2026-12-16 11:45", event_id="a", staff=["s1"]),
                   ev("Next lesson", "2026-12-16 12:00", "2026-12-16 14:00", event_id="b", staff=["s1"]))
    rows = myday.day_rows(books, _shift(), [], TODAY)
    assert [r["kind"] for r in rows] == ["shift", "booking", "booking"]  # 15 minutes: not a free row
    now = datetime(2026, 12, 16, 11, 50)
    rows = myday.day_rows(books, _shift(), [], TODAY, now=now)
    assert [r["kind"] for r in rows] == ["shift", "booking", "now", "booking"]
    assert rows[2]["words"] == "Now, 11:50 AM"
    # Another day has no now row.
    assert "now" not in [r["kind"] for r in myday.day_rows(books, _shift(), [], TODAY + timedelta(days=1), now=now)]


def test_free_gaps_stay_inside_the_shift_or_usual_hours_and_a_given_up_booking_frees_its_time():
    books = events(ev("Early", "2026-12-16 09:00", "2026-12-16 10:00", event_id="a", staff=["s1"]),
                   ev("Gone", "2026-12-16 11:00", "2026-12-16 12:00", event_id="g", staff=["s1"]),
                   ev("Late", "2026-12-16 16:00", "2026-12-16 17:00", event_id="b", staff=["s1"]))
    # Usual hours 9 to 3: the gap from 10:00 to 4:00 counts only to 3:00, and the booking they gave up is free time.
    rows = myday.day_rows(books, events(), [(time(9), time(15))], TODAY, gone={"g"})
    assert [r["words"] for r in rows if r["kind"] == "free"] == ["Free 10:00 AM–3:00 PM"]
    assert "g" in [r["event"]["event_id"] for r in rows if r["kind"] == "booking"]  # still listed
    # With no shift and no usual hours on file, the gaps between bookings count.
    rows = myday.day_rows(books, events(), [], TODAY)
    assert [r["words"] for r in rows if r["kind"] == "free"] == ["Free 10:00 AM–11:00 AM", "Free 12:00 PM–4:00 PM"]


# ---------------------------------------------------------------------------
# (b) The week's hours (pure)
# ---------------------------------------------------------------------------
def test_week_days_says_off_and_adds_up_to_the_weeks_hours(sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    staff = snap.staff[snap.staff["role"] != "volunteer"].sort_values("name")
    checked = 0
    for sid in staff["staff_id"]:
        rows = myday.week_days(snap.events, sid, TODAY)
        _, total, days = assistant.week_hours(snap.events, sid, TODAY)
        if not total:
            continue
        assert [r["day"] for r in rows] == [date(2026, 12, 14) + timedelta(days=i) for i in range(7)]
        assert myday.week_total(rows) == pytest.approx(total)
        assert sum(1 for r in rows if not r["off"]) == days
        for r in rows:
            short, spoken = myday.week_label(r)
            assert short.endswith("Off") == r["off"] and spoken.endswith("day off") == r["off"]
        checked += 1
    assert checked
    assert myday.week_label({"day": date(2026, 12, 15), "hours": 7.75, "off": False, "conflict": False}) == (
        "Tue 7\u00be h", "Tuesday, 7\u00be hours")
    assert myday.week_label({"day": date(2026, 12, 14), "hours": 0.0, "off": True, "conflict": False}) == (
        "Mon Off", "Monday, day off")
    assert myday.week_label({"day": date(2026, 12, 16), "hours": 1, "off": False, "conflict": True}) == (
        "Wed 1 h \u26a0\ufe0e", "Wednesday, 1 hour, conflict")


def test_what_changed_for_them_is_one_line_each_with_one_period():
    books = events(ev("Pickleball", "2026-12-16 15:45", "2026-12-16 17:00", event_id="p", staff=["s1"]),
                   ev("Hike", "2026-12-17 09:00", "2026-12-17 11:00", event_id="h", staff=["s1"], status="cancelled"),
                   ev("Same as ever", "2026-12-17 13:00", "2026-12-17 14:00", event_id="s", staff=["s1"]),
                   ev("Over", "2026-12-16 06:00", "2026-12-16 06:30", event_id="o", staff=["s1"]))
    changed = {"p": ["Moved from 12:00 PM · Mon Dec 14, 4:10 PM"], "o": ["Moved from 5:00 AM"]}
    found = myday.changes_for(books, lambda e: changed.get(e["event_id"], []), TODAY, TODAY + timedelta(days=7),
                              now=MORNING)
    assert [c["words"] for c in found] == ["Wed 3:45 PM · Pickleball: Moved from 12:00 PM.", "Thu 9:00 AM · Hike: Cancelled."]


# ---------------------------------------------------------------------------
# (c) A staff member confirms on the booking itself
# ---------------------------------------------------------------------------
def _waiting_today(snap, plans) -> tuple[str, str] | None:
    """A sample staff member with a booking today, still to start, that waits for their answer: (person, booking)."""
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, STAFF, sid)
        mine = rules.active(ui.on_day(snap.events, TODAY))
        mine = mine[planning.on_mask(mine, sid)]
        ids = my_schedule.unanswered(ctx, mine, sid, TODAY, TODAY, MORNING)
        if ids:
            return sid, ids[0]
    return None


def _plain(text: str) -> str:
    return re.sub(r"[\u00a0\u2060\u200b]", lambda m: " " if m.group() == "\u00a0" else "", html.unescape(text))


def test_confirm_the_day_once_and_cant_make_it_under_the_booking(monkeypatch, sample_snapshot):
    """Owner question 2 (the default, Dec 23, 2026): the day is confirmed once ("Confirm the day", or "Confirm" for
    one booking), each booking keeps only Can't make it, and To do never repeats it."""
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    found = _waiting_today(snap, plans)
    assert found, "a sample staff member has a booking today to confirm"
    sid, eid = found
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    yes, no = _button(at, f"my-{eid}-yes"), _button(at, f"my-{eid}-no")
    day_btn = _button(at, my_day.DAY_KEY)
    assert yes is None and no is not None and day_btn is not None and day_btn.label in ("Confirm the day", "Confirm")
    title = str(snap.events.set_index("event_id").loc[eid, "title"])
    todo_list = next((b for b in _blocks(at.main) if b.key == "home_todo_list"), None)
    assert todo_list is None or f"Confirm {title}<" not in _texts(todo_list)  # never twice
    db = _store(at)
    before = len(db.rows("confirmations"))
    day_btn.click().run()
    assert errors(at) == []
    rows = db.rows("confirmations")
    assert len(rows) > before and eid in set(rows.iloc[before:]["event_id"]) and set(rows.iloc[before:]["state"]) == {
        "confirmed"}
    # What it did, in place, once.
    assert sum("Confirmed Wed Dec 16" in _plain(str(m.value)) for m in at.markdown) == 1
    assert _button(at, my_day.DAY_KEY) is None
    todo_list = next((b for b in _blocks(at.main) if b.key == "home_todo_list"), None)
    assert todo_list is None or f"Confirm {title}<" not in _texts(todo_list)


def test_the_page_is_two_columns_on_a_computer_and_one_on_a_phone(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    sid, _ = _waiting_today(snap, plans)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == [] and len(at.columns) >= 2
    keys = _keys(at)
    assert _first(keys, "rb_hold_my_today") < _first(keys, "rb_my_week")  # the day on the left, the week right
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    keys = _keys(at)
    order = [_first(keys, k) for k in ("rb_hold_my_today", "rb_my_week", "home_todo_list")]
    assert order[0] < order[1] and (order[2] == -1 or order[1] < order[2])
    shown = _words(at)
    assert shown.index(">Today</h2>") < shown.index(">This week</h2>")
    if ">Coming up</h2>" in shown:
        assert shown.index(">This week</h2>") < shown.index(">Coming up</h2>")


# ---------------------------------------------------------------------------
# (d) A day off
# ---------------------------------------------------------------------------
def test_a_day_off_says_so_and_names_whats_next(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    act = rules.active(snap.events)
    pick = None
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        mine = act[planning.on_mask(act, sid)]
        for d in (TODAY + timedelta(days=i) for i in range(0, 5)):
            day = ui.on_day(mine, d)
            later = mine[mine["start"] > pd.Timestamp(d) + pd.Timedelta(days=1)]
            later = later[later["event_type"] != "time off"]
            if day[day["event_type"] != "time off"].empty and not later.empty:
                pick = sid, d
                break
        if pick:
            break
    assert pick, "a sample staff member has a day with nothing to work on"
    sid, d = pick
    _at(monkeypatch, datetime.combine(d, time(7)))
    at = open_as(monkeypatch, "home", STAFF, {"day": d.isoformat()}, view_person=sid)
    assert errors(at) == []
    shown = _words(at)
    assert re.search(r"You're off today\. Next: \w+ .* (AM|PM|all day), .+\.", shown), shown


def test_next_words():
    e = {"start": pd.Timestamp("2026-12-23 08:00"), "title": "Admin", "all_day": False}
    assert myday.next_words(e, date(2026, 12, 17)) == "Next: Wednesday 8:00 AM, Admin."
    assert myday.next_words(e, date(2026, 12, 22)) == "Next: Tomorrow 8:00 AM, Admin."
    assert myday.next_words(e, date(2026, 12, 1)) == "Next: Wed Dec 23 8:00 AM, Admin."
    assert myday.next_words({**e, "title": "Ski lesson · G.S."}, date(2026, 12, 17)).endswith("G.S.")  # one period


# ---------------------------------------------------------------------------
# (e) This week
# ---------------------------------------------------------------------------
def test_this_week_is_a_button_a_day_and_confirm_all_confirms_them_all(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    pick = None
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, STAFF, sid)
        week = rules.active(ui.in_range(snap.events, date(2026, 12, 14), date(2026, 12, 20)))
        week = week[planning.on_mask(week, sid) & (week["start"].dt.date >= date(2026, 12, 14))]
        ids = my_schedule.unanswered(ctx, week, sid, date(2026, 12, 14), date(2026, 12, 20), MORNING)
        if len(ids) >= 3:
            pick = sid, ids
            break
    assert pick, "a sample staff member has three or more shifts to confirm this week"
    sid, ids = pick
    # The day shown (Wednesday) has Confirm the day: Confirm all covers the week's other days only.
    by_id = snap.events.set_index("event_id")
    ids = [i for i in ids if pd.Timestamp(by_id.loc[i, "start"]).date() != TODAY]
    assert len(ids) >= 2
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    days = [_button(at, f"my_wk_{i}") for i in range(7)]
    assert all(days) and [b.label.split(ui.NBSP)[0] for b in days] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    names = at.session_state["_rb_btn_names"]
    assert re.match(r"Wednesday, (day off|[\d\u00bc\u00bd\u00be]+ hours?)", names["my_wk_2"]) and names[
        "my_wk_2"].endswith("(the day shown)")
    assert not any("." in b.label.split(ui.NBSP, 1)[-1] for b in days)  # hours in words, never a decimal
    every = _button(at, "my-week-all")
    assert every is not None and every.label == f"{answer.confirm_all_label(len(ids))} this week"
    db = _store(at)
    before = len(db.rows("confirmations"))
    every.click().run()
    assert errors(at) == []
    rows = db.rows("confirmations")
    assert len(rows) == before + len(ids) and set(rows.iloc[-len(ids):]["event_id"]) == set(ids)
    assert _button(at, "my-week-all") is None
    # A day's button moves the page to that day.
    _button(at, "my_wk_4").click().run()
    assert errors(at) == [] and at.session_state[ui.DAY_KEY] == date(2026, 12, 18)


# ---------------------------------------------------------------------------
# (f) Could you take one?
# ---------------------------------------------------------------------------
def _take_one(snap, plans):
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, STAFF, sid)
        d = my_day.Day.__new__(my_day.Day)
        d.day = d.today = TODAY
        d.sid, d.now = sid, MORNING
        found = my_day.take_ones(ctx, d)
        if found:
            return sid, found
    return None


def test_could_you_take_one_offers_a_need_they_are_free_for_until_they_say_they_cant(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    found = _take_one(snap, plans)
    assert found, "a sample staff member is free for an open need in their program this week"
    sid, needs = found
    assert len(needs) <= my_day.TAKE_SHOWN
    ev_, kind = needs[0]
    eid = str(ev_["event_id"])
    assert not planning.on_it(ev_, sid) and pd.Timestamp(ev_["start"]) > pd.Timestamp(MORNING)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    box = next(b for b in _blocks(at.main) if b.key == my_day.TAKE_BOX)
    assert "Could you take one?" in _texts(box) and "You're free then." in _plain(_texts(box))
    hands = [b for b in at.button if b.label == "I can take this"]
    assert hands
    head, _ = my_day.take_words(ev_, kind)
    assert head in _words(at)
    # They say they can't make it: it's never offered to them here again.
    db = _store(at)
    db.confirm_shift(STAFF, sid, sid, eid, "declined", summary="Someone can't make it")
    at.run()
    assert errors(at) == []
    assert head not in _words(at)


# ---------------------------------------------------------------------------
# (g) A volunteer's shift day
# ---------------------------------------------------------------------------
def _volunteer_days(snap) -> tuple[str, date, date] | None:
    """A sample volunteer, a day with a shift of theirs, and a day with none (the first sooner than the second
    isn't needed)."""
    act = rules.active(snap.events)
    for sid in snap.staff.loc[snap.staff["role"] == "volunteer"].sort_values("name")["staff_id"]:
        mine = act[planning.on_mask(act, sid) & (act["event_type"] != "time off")]
        days = {pd.Timestamp(s).date() for s in mine["start"]}
        on = [d for d in sorted(days) if TODAY <= d <= TODAY + timedelta(days=4)]
        off = [d for d in (TODAY + timedelta(days=i) for i in range(5)) if d not in days]
        if on and off:
            return sid, on[0], off[0]
    return None


def test_a_volunteers_shift_comes_first_on_a_shift_day_with_confirm_and_add_to_my_calendar(monkeypatch,
                                                                                            sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    found = _volunteer_days(snap)
    assert found, "a sample volunteer has a shift day and a day off in the sample's week"
    sid, on, off = found
    _at(monkeypatch, datetime.combine(on, time(6)))
    at = open_as(monkeypatch, "home", VOL, {"day": on.isoformat()}, view_volunteer=sid)
    assert errors(at) == []
    # Plant a spot offered to them, so Spots that need you is on the page too.
    from .test_signoff import _volunteer_spot
    spot, _vol = _volunteer_spot(sample_snapshot)
    db = _store(at)
    if spot is not None and pd.Timestamp(spot["start"]) > pd.Timestamp(datetime.combine(on, time(6))):
        db.offer_shift(VT, spot["event_id"], "volunteers", [sid])
        at.run()
        assert errors(at) == []
    keys = _keys(at)
    card = keys.index(volunteer_day.NEXT_BOX)
    assert "Today, " in _plain(_texts(next(b for b in _blocks(at.main) if b.key == volunteer_day.NEXT_BOX)))
    if volunteer_day.SPOTS_BOX in keys:
        assert card < keys.index(volunteer_day.SPOTS_BOX)
    [dl] = [d for d in at.get("download_button") if d.proto.label == "Add to my calendar"]
    assert dl is not None
    assert "Questions on the day? Ask the volunteer team." in _words(at)
    # Another day, with no shift that day: their next shift still comes first (reconcile question C), then any
    # spots; no empty "Nothing booked today." line above it.
    _at(monkeypatch, datetime.combine(off, time(6)))
    at = open_as(monkeypatch, "home", VOL, {"day": off.isoformat()}, view_volunteer=sid)
    assert errors(at) == []
    keys = _keys(at)
    assert "Nothing booked today." not in _words(at)
    if volunteer_day.SPOTS_BOX in keys and volunteer_day.NEXT_BOX in keys:
        assert keys.index(volunteer_day.NEXT_BOX) < keys.index(volunteer_day.SPOTS_BOX)


def test_picking_up_a_spot_today_keeps_the_list_where_it_was_clicked(monkeypatch, sample_snapshot):
    """A spot picked up for today makes it the volunteer's shift day, whose card comes first: never on the run the
    answer is given (its line shows in the row's place, and nothing moves under the click), only from the next click
    on."""
    from .test_signoff import _volunteer_spot
    spot, vol = _volunteer_spot(sample_snapshot)
    if spot is None:
        pytest.skip("No sample booking short of volunteers with a volunteer free then")
    day = pd.Timestamp(spot["start"]).date()
    _at(monkeypatch, datetime.combine(day, time(6)))
    at = open_as(monkeypatch, "home", VOL, {"day": day.isoformat()}, view_volunteer=vol)
    assert errors(at) == []
    db = _store(at)
    db.offer_shift(VT, spot["event_id"], "volunteers", [vol])
    at.run()
    assert errors(at) == []

    def spots_first(keys: list[str]) -> bool:
        return volunteer_day.NEXT_BOX not in keys or keys.index(volunteer_day.SPOTS_BOX) < keys.index(
            volunteer_day.NEXT_BOX)
    before = spots_first(_keys(at))
    [pick] = [b for b in at.button if str(b.key or "").endswith("-pick")]
    pick.click().run()
    [take] = [b for b in at.button if str(b.key or "").endswith("-take")]
    take.click().run()
    assert errors(at) == []
    assert db.rows("shift_offers").iloc[-1]["status"] == "taken"
    keys = _keys(at)
    assert "yours" in _plain(_texts(next(b for b in _blocks(at.main) if b.key == volunteer_day.SPOTS_BOX)))
    assert spots_first(keys) == before  # the answer run moves nothing
    at.run()  # the next click: their shift today comes first
    assert errors(at) == []
    keys = _keys(at)
    card = next(b for b in _blocks(at.main) if b.key == volunteer_day.NEXT_BOX)
    assert "Today, " in _plain(_texts(card))
    if volunteer_day.SPOTS_BOX in keys:
        assert keys.index(volunteer_day.NEXT_BOX) < keys.index(volunteer_day.SPOTS_BOX)


def test_confirm_on_the_volunteers_card(monkeypatch, sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    sid, on, _ = _volunteer_days(snap)
    _at(monkeypatch, datetime.combine(on, time(6)))
    at = open_as(monkeypatch, "home", VOL, {"day": on.isoformat()}, view_volunteer=sid)
    yes = _button(at, "vol-next-yes")
    if yes is None:
        pytest.skip("The volunteer's shift that day is answered already in the sample")
    db = _store(at)
    yes.click().run()
    assert errors(at) == [] and db.rows("confirmations").iloc[-1]["state"] == "confirmed"
    card = next(b for b in _blocks(at.main) if b.key == volunteer_day.NEXT_BOX)
    assert "Confirmed: " in _texts(card) and _button(at, "vol-next-yes") is None


def test_the_calendar_file_holds_that_one_shift_and_nobody_elses_name(sample_snapshot):
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    vols = snap.staff[snap.staff["role"] == "volunteer"]
    act = rules.active(snap.events)
    # A booking with a volunteer on it and notes, as on the shared calendars.
    shifts = act[act["staff"].apply(lambda s: bool(set(s) & set(vols["staff_id"])))]
    e = shifts.iloc[0].to_dict()
    e["notes"] = "Interns/Volunteer: " + ", ".join(vols["name"])
    text = volunteer_day.shift_ics(e).decode("utf-8")
    assert text.count("BEGIN:VEVENT") == 1
    for name in vols["name"]:
        assert name not in text and name.split()[0] not in text.replace("\r\n ", "")
    assert "Interns/Volunteer" not in text


def test_a_volunteers_shifts_count_the_other_volunteers_never_name_them(monkeypatch, sample_snapshot):
    """The next-shift card counts the other volunteers ("You're one of 5 volunteers"); Your shifts under it named
    them ("5 volunteers: Lark S., Tavi S., …"), uneven on one page (cp3a #23). Both count them now."""
    snap, _ = _merged(Store.open("sample"), sample_snapshot)
    found = _volunteer_days(snap)
    assert found
    sid, on, _off = found
    _at(monkeypatch, datetime.combine(on, time(6)))
    at = open_as(monkeypatch, "home", VOL, {"day": on.isoformat()}, view_volunteer=sid)
    assert errors(at) == []
    box = next(b for b in _blocks(at.main) if b.key == volunteer_day.SHIFTS_BOX)
    shown = _plain(_texts(box))
    others = snap.staff[(snap.staff["role"] == "volunteer") & (snap.staff["staff_id"] != sid)]
    for name in others["name"]:
        short = f"{name.split()[0]} {name.split()[-1][0]}."
        assert short not in shown, (short, shown[:300])


def test_a_volunteers_to_do_never_points_at_a_shift_confirm_all_answers():
    """cp3a #2: To do said "First: confirm Team Flyers, Sat, Jan 9" while four sooner shifts waited and Your shifts
    had "Confirm all 5 shifts". A single Confirm that Confirm all covers is shown on Home already, as is the card's
    own; with one shift waiting there is no Confirm all, so its Confirm stays in To do."""
    from roundup import todo
    far = todo.Todo(key="c-far", title="Confirm Team Flyers", action="confirm", event_ids=("far",))
    card = {"event_id": "soon"}
    waiting = ["soon", "next", "far"]
    assert volunteer_day.shown_here(far, card, waiting)  # Confirm all covers it
    assert volunteer_day.shown_here(todo.Todo(key="c-soon", title="Confirm", action="confirm", event_ids=("soon",)),
                                    card, ["soon"])  # the card's own Confirm
    assert not volunteer_day.shown_here(far, None, ["far"])  # alone: no Confirm all, so To do keeps it
    every = todo.Todo(key="all", title="Confirm all", action="confirm_all", event_ids=("soon", "next", "far"))
    assert volunteer_day.shown_here(every, card, waiting)
    other = todo.Todo(key="offer", title="Pick it up", action="offer", event_ids=("far",))
    assert not volunteer_day.shown_here(other, card, waiting)
