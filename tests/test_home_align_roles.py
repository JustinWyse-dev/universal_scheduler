"""Wave 16, home-roles: everyone else's Home brought into line with the whole-tool design.

(a)-(f) a staff member confirms the day once, is asked nothing twice and nothing on their own time off, and reads
hours in words; (g) Home's Conflicts pop-up draws the Conflicts page's pane; (h) To do's Find someone opens Fill this
booking with Back to To do; (i) the volunteer team's board: one count, How soon, Offer it, nothing twice; (j) Groups'
Confirmed without a check and holds striped; (k) Lodge's closed rooms with their reason, no box that scrolls; (l) Who's
working in names and hours in words, a name opening Someone's schedule only for planners; (m) a volunteer's next
shift first, with Confirm.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder and the
clock pinned; sample people are never named here: the sample is searched for what a test needs."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import data, myday, planning, resday, rules, seats, ui
from roundup import config as C
from roundup.store import Store
from roundup.views import answer, assign, conflicts as conflicts_view, fill, groups_home, home, lodge_home, my_day
from roundup.views import my_schedule, team_day, team_home, volunteer_day

from .conftest import ev, events
from .test_home import _merged, _person, _store
from .test_pages import errors, open_as
from .test_polish_home import _blocks, _texts

STAFF, VOL, VT, PM = "Staff member", "Volunteer", "Volunteer team", "Program manager"
LODGE, GROUPS = "Lodge & operations", "Group reservations"
TODAY = date(2026, 12, 16)                  # a Wednesday in the sample's weeks
MORNING = datetime(2026, 12, 16, 7, 0)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: MORNING)


def _plain(text: str) -> str:
    return re.sub(r"[\u00a0\u2060\u200b]", lambda m: " " if m.group() == "\u00a0" else "", html.unescape(str(text)))


def _words(at) -> str:
    return _plain(" ".join([str(m.value) for m in at.markdown] + [b.label for b in at.button]
                           + [str(c.value) for c in at.caption]))


def _keys(at) -> list[str]:
    return [str(getattr(b, "key", "") or "") for b in _blocks(at.main)]


def _button(at, key: str):
    return next((b for b in at.button if b.key == key), None)


def _todo_texts(at) -> str:
    found = next((b for b in _blocks(at.main) if b.key == "home_todo_list"), None)
    return "" if found is None else _texts(found)


def _staff_waiting(snap, plans, at_least: int = 1):
    """A sample staff member with at least `at_least` bookings today, still to start, waiting for their answer:
    (person, those booking ids)."""
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, STAFF, sid)
        mine = rules.active(ui.on_day(snap.events, TODAY))
        mine = mine[planning.on_mask(mine, sid)]
        ids = my_schedule.unanswered(ctx, mine, sid, TODAY, TODAY, MORNING)
        if len(ids) >= at_least:
            return sid, ids
    return None


# ---------------------------------------------------------------------------
# (a) The day's asks (pure)
# ---------------------------------------------------------------------------
def test_a_shift_and_the_bookings_inside_it_are_one_ask():
    evs = events(
        ev("Recreation support", "2026-12-16 08:30", "2026-12-16 15:30", event_id="sh", staff=["s1"],
           event_type="staff shift"),
        ev("Morning lesson", "2026-12-16 09:00", "2026-12-16 10:00", event_id="a", staff=["s1"]),
        ev("Noon lesson", "2026-12-16 12:00", "2026-12-16 13:00", event_id="b", staff=["s1"]),
        ev("Evening meeting", "2026-12-16 17:00", "2026-12-16 18:00", event_id="m", staff=["s1"],
           event_type="meeting"),
        ev("Someone else's", "2026-12-16 09:00", "2026-12-16 10:00", event_id="x", staff=["s2"]),
        ev("Time off", "2026-12-16 00:00", "2026-12-17 00:00", event_id="off", staff=["s1"], event_type="time off",
           all_day=True),
    )
    groups = myday.day_groups(evs, "s1", TODAY)
    assert [g["ids"] for g in groups] == [["sh", "a", "b"], ["m"]]
    # counts.day_groups' words (the one way To do and My day say a person's day, tests/test_counts.py).
    assert groups[0]["words"] == "your shift and 2 lessons" and groups[1]["words"] == "1 meeting"
    assert groups[0]["lead"] == "sh" and groups[1]["lead"] == "m"
    assert myday.day_words(groups, evs) == "your shift, 2 lessons and 1 meeting"
    assert myday.day_words(groups[:1], evs) == "your shift and 2 lessons"
    # Another day, or nobody's: nothing to ask.
    assert myday.day_groups(evs, "s1", TODAY + timedelta(days=1)) == []
    assert answer.confirm_day_words(TODAY, "your shift and 2 lessons") == "Confirmed Wed Dec 16: your shift and 2 lessons"


# ---------------------------------------------------------------------------
# (b) One Confirm the day, no Confirm on a row
# ---------------------------------------------------------------------------
def test_the_day_has_one_confirm_and_each_booking_keeps_only_cant_make_it(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    found = _staff_waiting(snap, plans)
    assert found, "a sample staff member has a booking today to confirm"
    sid, ids = found
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    yes = [b for b in at.button if str(b.key or "").endswith("-yes")]
    assert yes == []  # no Confirm on a row, in To do or on the card
    [day_btn] = [b for b in at.button if b.key == my_day.DAY_KEY]
    assert day_btn.label == (answer.CONFIRM_DAY if len(ids) > 1 else "Confirm")
    for eid in ids:
        assert _button(at, f"my-{eid}-no") is not None or _button(at, f"now-{eid}-no") is not None or any(
            str(b.key or "").endswith(f"{eid}-no") for b in at.button), eid


# ---------------------------------------------------------------------------
# (c) One write for the day; a booking added later asks again
# ---------------------------------------------------------------------------
def test_confirm_the_day_saves_every_booking_at_once_and_a_booking_added_later_asks_again(monkeypatch,
                                                                                          sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    found = _staff_waiting(snap, plans)
    assert found
    sid, ids = found
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    db = _store(at)
    before = len(db.rows("confirmations"))
    _button(at, my_day.DAY_KEY).click().run()
    assert errors(at) == []
    rows = db.rows("confirmations").iloc[before:]
    assert set(rows["event_id"]) == set(ids) and set(rows["state"]) == {"confirmed"} and len(rows) == len(ids)
    assert sum("Confirmed Wed Dec 16" in _plain(m.value) for m in at.markdown) == 1  # what it did, once
    assert _button(at, my_day.DAY_KEY) is None
    # A booking put on them afterwards has no answer: Confirm shows again (for that one).
    act = rules.active(ui.on_day(snap.events, TODAY))
    later = act[(act["start"] > pd.Timestamp(MORNING) + pd.Timedelta(hours=1))
                & ~planning.on_mask(act, sid) & act["event_type"].isin(planning.CONFIRM_TYPES)
                & (act["event_type"] != "time off")].sort_values("start")
    assert not later.empty
    eid = str(later.iloc[0]["event_id"])
    db.add("assignments", PM, "A booking added later", event_id=eid, kind="staff", value=sid, status="published")
    at.run()
    assert errors(at) == []
    again = _button(at, my_day.DAY_KEY)
    assert again is not None and again.label in (answer.CONFIRM_DAY, "Confirm")


# ---------------------------------------------------------------------------
# (d) To do never lists what the page shows
# ---------------------------------------------------------------------------
def test_to_do_leaves_out_every_row_the_page_already_shows():
    def row(key, action, ids):
        return SimpleNamespace(key=key, action=action, event_ids=list(ids))
    found = [row("c1", "confirm", ["a"]), row("c2", "confirm", ["z"]), row("all", "confirm_all", ["w1", "w2"]),
             row("all2", "confirm_all", ["q1", "q2"]), row("o", "offer", ["s"]), row("p", "page", [])]
    kept = my_day.todo_rest(found, {"a"}, ["w2"])
    assert [t.key for t in kept] == ["c2", "all2", "p"]


def test_a_staff_members_to_do_never_repeats_a_confirm_shown_on_the_page(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    sid, ids = _staff_waiting(snap, plans)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    shown = _todo_texts(at)
    for eid in ids:
        title = str(snap.events.set_index("event_id").loc[eid, "title"])
        assert f"Confirm {title}<" not in shown


# ---------------------------------------------------------------------------
# (e) Nothing asked on their own time off
# ---------------------------------------------------------------------------
def test_a_booking_on_their_own_time_off_asks_nothing_and_says_so(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    sid, ids = _staff_waiting(snap, plans)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert _button(at, my_day.DAY_KEY) is not None
    _store(at).propose_availability(STAFF, sid, sid, "Time off", "availability_exceptions", day=TODAY, kind="off")
    at.run()
    assert errors(at) == []
    assert _button(at, my_day.DAY_KEY) is None  # nothing to confirm on a day off
    for eid in ids:
        assert not any(str(b.key or "").endswith((f"{eid}-yes", f"{eid}-no")) for b in at.button), eid
    assert my_day.TIME_OFF_LINE in _words(at)


# ---------------------------------------------------------------------------
# (f) Hours in words
# ---------------------------------------------------------------------------
def test_hours_are_words_never_a_decimal(monkeypatch, sample_snapshot):
    assert myday.hours_spoken(7.75) == "7\u00be hours"
    assert myday.hours_spoken(1) == "1 hour" and myday.hours_spoken(0.5) == "\u00bd hour"
    assert myday.hours_short(35.75) == "35\u00be h" and myday.hours_short(8) == "8 h"
    assert myday.hours_short(7.7) == "7\u00be h"  # to the nearest quarter
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    sid, _ = _staff_waiting(snap, plans)
    at = open_as(monkeypatch, "home", STAFF, {"day": TODAY.isoformat()}, view_person=sid)
    assert errors(at) == []
    assert not re.search(r"\b\d+\.\d+ ?(h\b|hours?)", _words(at))


# ---------------------------------------------------------------------------
# (g) Home's Conflicts pop-up draws the Conflicts page's pane
# ---------------------------------------------------------------------------
def test_homes_conflicts_pop_up_draws_the_conflicts_pane(monkeypatch):
    drawn = []

    def pane(ctx, hit, *, page, key, phone=False):
        drawn.append((hit, page, key))
        import streamlit as st
        st.markdown(f"PANE {hit['rule_id']}")

    monkeypatch.setattr(conflicts_view, "hit_pane", pane, raising=False)
    hit = {"rule_id": "room_double_booked", "key": "k1"}
    monkeypatch.setattr(home, "conflicts_opened", lambda ctx, open_conf, keys: [
        {"key": "k1", "hit": hit, "ids": [], "head": "Two bookings in one room"}])
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()},
                 **{home.CONFLICTS: {"day": TODAY.isoformat(), "keys": ["k1"], "program": "", "title": ""}})
    assert errors(at) == []
    assert drawn and drawn[0][0] == hit and drawn[0][1] == home.PAGE
    assert any("PANE room_double_booked" in str(m.value) for m in at.markdown)
    assert home.conflicts_heading(2, date(2026, 12, 24)) in ("2 conflicts on Thu Dec 24",) or \
        home.conflicts_heading(2, date(2026, 12, 24)).endswith("on Thu Dec 24")


def _room_hit_today() -> str:
    """The key of a room double-booked on TODAY in the sample, which Lodge & operations decides (found by what it
    is, never by counting the sample's hits)."""
    snap = data.load_snapshot("sample")
    v = rules.run_all_checks(snap.events, snap.staff, snap.resources)
    keys = v.loc[(v["date"] == TODAY) & (v["rule_id"] == "room_double_booked"), "key"].tolist()
    assert keys, "the sample plants a room double-booked on its Wednesday"
    return str(keys[0])


def test_homes_conflicts_pop_up_keeps_a_line_for_the_last_conflict_answered_then_close_ends_it(monkeypatch):
    """Wave 16 left this: answering the last conflict in Home's Conflicts pop-up closed it with no word of what
    was done. Now the answered hit leaves its line in its place (Fine as booked, with Withdraw), the heading says
    nothing is left, and Close ends the pop-up."""
    key = _room_hit_today()
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()},
                 **{home.CONFLICTS: {"day": TODAY.isoformat(), "keys": [key], "program": "", "title": ""}})
    assert errors(at) == []
    why = [r for r in at.radio if r.label == "Why it's fine as booked"]
    assert why, "Lodge & operations may say a room double-booking is fine as booked"
    why[0].set_value("They share it")
    save = [b for b in at.button if str(b.key or "").startswith("fab-save-")]
    save[0].click().run()
    assert errors(at) == []
    assert home.CONFLICTS in at.session_state  # the pop-up is still open
    words = " ".join(str(m.value) for m in at.markdown)
    assert "Fine as booked: They share it." in words
    assert home.nothing_left_heading(TODAY) in words
    assert [b for b in at.button if b.label == "Withdraw"], "Withdraw stays where it was done"
    at.button(key="home-conf-close").click().run()
    assert errors(at) == [] and home.CONFLICTS not in at.session_state


def test_a_conflicts_count_opens_on_its_hits_as_they_are_now(monkeypatch):
    """What a click did to a hit before (conflicts.JUST) is forgotten when a count opens the pop-up again."""
    import streamlit as st
    state = {conflicts_view.JUST: {"k1": {"kind": "in_hand"}, "k2": {"kind": "fix"}}}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(ui, "_close_details", lambda: None)
    home._open_conflicts(TODAY.isoformat(), ["k1"])
    assert list(state[conflicts_view.JUST]) == ["k2"] and state[home.CONFLICTS]["keys"] == ["k1"]
    assert home.nothing_left_heading(TODAY) == "Nothing left to decide on Wed Dec 16"
    assert home.nothing_left_heading(TODAY, "Conflicts this week") == "Nothing left to decide in this list"


# ---------------------------------------------------------------------------
# (h) To do's Find someone opens Fill this booking with Back to To do
# ---------------------------------------------------------------------------
def test_find_someone_opens_fill_with_back_to_to_do(monkeypatch):
    import streamlit as st
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    home.open_fill("e1", page=home.PAGE, back="todo")  # fill.open_fill: the Fill pop-up, saying it came from To do
    assert state[assign.ASSIGN]["event_id"] == "e1" and state[assign.ASSIGN]["back"] == "todo"
    called = []
    monkeypatch.setattr(fill, "open_fill", lambda *a, **k: called.append((a, k)))
    home.open_fill("e2", page=home.PAGE, back="todo")
    assert called and called[0][0][0] == "e2" and called[0][1]["back"] == "todo"
    # To do's own button passes it.
    buttons = []
    monkeypatch.setattr(home.st, "button", lambda *a, **k: buttons.append((a, k)))
    monkeypatch.setattr(home.st, "page_link", lambda *a, **k: None)
    monkeypatch.setattr(ui, "name_button", lambda *a, **k: None)
    ctx = SimpleNamespace(can=lambda right: True, by_id={"e3": {"event_id": "e3"}}, store=None)
    t = SimpleNamespace(key="assign-e3", action="assign", event_ids=["e3"], label="Find someone", title="Lesson",
                        page="assign", params={}, staff_id="")
    home._todo_actions(ctx, t, "k", ("todo", "k", None))
    find = [k for a, k in buttons if k.get("on_click") is home.open_fill]
    assert find and find[0]["kwargs"]["back"] == "todo"


# ---------------------------------------------------------------------------
# (i) The volunteer team's board: one count, How soon, Offer it, nothing twice
# ---------------------------------------------------------------------------
def test_how_soon_sums_to_the_open_seats():
    now = datetime(2026, 12, 16, 7, 0)
    starts = ["2026-12-16 10:00", "2026-12-17 09:00", "2026-12-19 09:00", "2026-12-30 09:00", "2026-12-16 06:00"]
    found = seats.how_soon(starts, now, [2, 1, 3, 1, 1])
    assert found == {"Today": 3, "Tomorrow": 1, "In 2 to 7 days": 3, "Later": 1}
    assert seats.how_soon(starts, now) == {"Today": 2, "Tomorrow": 1, "In 2 to 7 days": 1, "Later": 1}
    assert seats.how_soon_words(found) == "Today 3 \u00b7 Tomorrow 1 \u00b7 In 2 to 7 days 3 \u00b7 Later 1"
    rows = [{"date": date(2026, 12, 16), "need": 3, "have": 1, "state": seats.OPEN, "event_id": "a"},
            {"date": date(2026, 12, 18), "need": 1, "have": 0, "state": seats.OPEN, "event_id": "b"},
            {"date": date(2026, 12, 18), "need": 1, "have": 1, "state": seats.FILLED, "event_id": "c"}]
    soon = seats.how_soon([r["date"] for r in rows], now, [seats.open_of(r) for r in rows])
    assert sum(soon.values()) == seats.open_seats(rows) == 3
    words = seats.counter_words(rows, "", date(2026, 12, 16), 0, days=14)
    assert words == "Volunteer spots short: ! 3 spots on 2 bookings in the next 14 days"


def test_the_team_board_opens_on_today_and_tomorrow_and_never_lists_an_urgent_spot_twice(monkeypatch):
    at = open_as(monkeypatch, "home", VT, {"day": TODAY.isoformat()})
    assert errors(at) == []
    shown = _words(at)
    assert "Offer a spot" not in shown
    assert set(at.session_state[team_home.SOON_KEY]) == set(seats.SOON_FIRST)
    assert not [s for s in at.get("segmented_control") if getattr(s, "key", None) == team_home.WINDOW_KEY]
    flat = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", shown))
    assert re.search(r"Volunteer spots short: ! \d+ spots? on \d+ bookings?.* in the next 14 days|No volunteer spots "
                     r"short in the next 14 days", flat)
    # A booking in Urgent spots to offer: its board row points up there, never a second button.
    pointing = 0
    for row in (b for b in _blocks(at.main) if str(getattr(b, "key", "") or "").startswith(("rb_vt_row_",
                                                                                            "rb_vt_card_"))):
        said = _texts(row)
        buttons = [str(x.key or "") for x in row if getattr(x, "type", "") == "button"]
        if team_home.IN_URGENT in said or team_home.ASKED_URGENT in said:
            pointing += 1
            assert not [k for k in buttons if k.startswith("vt-offer-")]
    assert pointing  # the sample's soonest spots are in Urgent spots to offer
    # To do's volunteer-spots row isn't drawn here: the board lists them.
    assert not any(str(getattr(b, "key", "") or "").endswith(home.TEAM_SPOTS_ROW) for b in _blocks(at.main))


def test_a_booking_in_urgent_spots_has_words_not_a_second_button(monkeypatch):
    import streamlit as st
    said, pressed = [], []
    monkeypatch.setattr(st, "markdown", lambda body, **k: said.append(body))
    monkeypatch.setattr(st, "button", lambda *a, **k: pressed.append(a))
    ctx = SimpleNamespace(store=object(), view=SimpleNamespace(role=VT))
    row = {"state": seats.OPEN, "event_id": "e1", "what": "Lesson", "when": "Today 3:00 PM", "asked_by": ""}
    team_home._step(ctx, row, None, 0, urgent={"e1"})
    assert pressed == [] and team_home.IN_URGENT in said[-1]
    team_home._step(ctx, dict(row, state=seats.ASKED, asked_by=PM), None, 0, urgent={"e1"})
    assert pressed == [] and team_home.ASKED_URGENT in said[-1]
    monkeypatch.setattr(ui, "name_button", lambda *a, **k: None)
    monkeypatch.setattr(team_home.rstore, "can_offer", lambda role, kind: True)
    team_home._step(ctx, row, {"event_id": "e1"}, 0, urgent=set())
    assert pressed and pressed[-1][0] == team_home.OFFER_IT == "Offer it"


# ---------------------------------------------------------------------------
# (j) Groups: Confirmed without a check, holds striped
# ---------------------------------------------------------------------------
def test_groups_confirmed_has_no_check_and_a_hold_is_striped_not_dashed():
    rows = [{"name": "Scout Troop", "ids": ["a"], "people": "12", "status": "confirmed", "today": [("10:30 AM", "x")],
             "rooms": [], "stay": "", "what": "", "first": TODAY},
            {"name": "Therapy Group", "ids": ["b"], "people": "8", "status": "hold", "today": [("12:45 PM", "y")],
             "rooms": [], "stay": "", "what": "", "first": TODAY}]
    page = groups_home.table_html(rows, TODAY, TODAY)
    assert ">Confirmed<" in page and "\u2713" not in page
    assert "rb-gh-held" in page
    held = re.search(r"\.rb-gh-held\s*\{[^}]*\}", groups_home.CSS)
    assert held and "repeating-linear-gradient" in held.group(0) and "dashed" not in held.group(0)


# ---------------------------------------------------------------------------
# (k) Lodge: closed with its reason, hatched, no box that scrolls
# ---------------------------------------------------------------------------
def test_a_closed_room_gives_its_reason_and_the_key_says_hatched():
    assert resday.closed_words({"title": "CLOSED - MPR2: floor refinishing", "rooms": ["MPR2"]}) == \
        "Closed: floor refinishing"
    assert resday.closed_words({"title": "Board Room is closed", "rooms": ["Board Room"]}) == "Closed"
    assert resday.closed_words({"title": "Unavailable: MPR2, MPR3", "rooms": ["MPR2", "MPR3"]}) == "Closed"
    assert resday.closed_words({"title": "CLOSED - HVAC work", "rooms": []}) == "Closed: HVAC work"
    assert "hatched: closed" in lodge_home.KEY_LINE and "dashed: double-booked" in lodge_home.KEY_LINE


def test_twenty_lanes_fold_under_one_line_and_nothing_scrolls():
    lanes = [{"name": f"Room {i}", "problem": i in (17, 18)} for i in range(20)]
    shown, more = lodge_home.folded(lanes)
    assert len(shown) == lodge_home.LANES_SHOWN and more == 10
    assert {ln["name"] for ln in shown} >= {"Room 17", "Room 18"}  # problems first, never folded away
    assert lodge_home.more_words(more) == "10 more rooms and vehicles in use\u00a0· Show"
    shown, more = lodge_home.folded(lanes, opened=True)
    assert len(shown) == 20
    # A day the whole lodge turns over flags every room: those fold too, but a double-booked lane never does.
    lanes = [{"name": f"Lodge Room {i}", "problem": True, "line": "Leaves 10:00 AM · \u26a0\ufe0e Turnover over the limit"}
             for i in range(25)] + [{"name": "Bus 05", "problem": True,
                                     "line": f"{resday.DOUBLE_WORDS} 9:30\u201310:45 AM"}]
    shown, more = lodge_home.folded(lanes)
    assert len(shown) == lodge_home.LANES_SHOWN and shown[0]["name"] == "Bus 05" and more == 16
    assert lodge_home.folded_problems(lanes, shown) == 16
    assert lodge_home.more_words(16, 16) == "16 more rooms and vehicles in use, 16 with a problem\u00a0· Show"
    assert "rb-lg-scroll" not in lodge_home.CSS and "overflow-y" not in lodge_home.CSS


def test_lodges_home_draws_no_scroll_box(monkeypatch):
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()})
    assert errors(at) == []
    page = " ".join(str(m.value) for m in at.markdown)
    assert "rb-lg-scroll" not in page
    assert not [b for b in _blocks(at.main) if "scroll" in str(getattr(b, "key", "") or "")]


# ---------------------------------------------------------------------------
# (l) Who's working: names, hours in words, a name opens Someone's schedule for planners only
# ---------------------------------------------------------------------------
def _working_rows():
    return [{"name": "Pat Example", "staff_id": "pat-example", "role": "Instructor", "department": "Recreation",
             "first": pd.Timestamp("2026-12-16 08:00"), "last": pd.Timestamp("2026-12-16 15:45"), "hours": 7.75,
             "week": {"hours": 22.5, "limit": 40, "over": False}, "on": [("8:00 AM", "Archery · Morning Group")],
             "ids": ["e1"]}]


def test_whos_working_is_hours_in_words_and_a_name_opens_their_schedule_for_planners(monkeypatch):
    tokens = []

    def token(staff_id, day):
        tokens.append(staff_id)
        return f"person:{staff_id}:{day.isoformat()}"

    monkeypatch.setattr(team_day, "person_token", token, raising=False)
    planner = home.working_html(_working_rows(), TODAY, plans=True)
    assert tokens == ["pat-example"] and "person:pat-example:2026-12-16" in planner
    assert "7\u00be hours" in planner and "22\u00bd of 40" in html.unescape(planner).replace("\u2060", "")
    assert not re.search(r"\d+\.\d+", re.sub(r"<[^>]+>", " ", planner).replace("width:", ""))
    tokens.clear()
    staff = home.working_html(_working_rows(), TODAY, plans=False)
    assert tokens == [] and "data-rb-open" not in staff and "Hours" not in staff and "7\u00be" not in staff
    assert "<strong>Pat Example</strong>" in staff
    # Over the limit: words and a navy clock, never red.
    over = home.week_bar_html({"hours": 44, "limit": 40, "over": True})
    assert "Over the limit" in over and "red" not in over.lower()


# ---------------------------------------------------------------------------
# (m) A volunteer's next shift comes first, with Confirm
# ---------------------------------------------------------------------------
def test_a_volunteers_next_shift_comes_first_with_confirm(monkeypatch, sample_snapshot):
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    act = rules.active(snap.events)
    pick = None
    for sid in snap.staff.loc[snap.staff["role"] == "volunteer"].sort_values("name")["staff_id"]:
        mine = act[planning.on_mask(act, sid) & (act["event_type"] != "time off")
                   & (act["start"] > pd.Timestamp(MORNING))].sort_values("start")
        if mine.empty:
            continue
        nxt = mine.iloc[0].to_dict()
        if not planning.answer_for(plans, nxt["event_id"], sid) and answer.answerable(nxt, MORNING):
            pick = sid, nxt
            break
    assert pick, "a sample volunteer has a shift coming that waits for their answer"
    sid, nxt = pick
    at = open_as(monkeypatch, "home", VOL, {"day": TODAY.isoformat()}, view_volunteer=sid)
    assert errors(at) == []
    from .test_signoff import _volunteer_spot
    from .test_personal_home import VT as TEAM
    spot, _vol = _volunteer_spot(sample_snapshot)
    if spot is not None and str(spot["event_id"]) != str(nxt["event_id"]):
        _store(at).offer_shift(TEAM, spot["event_id"], "volunteers", [sid])
        at.run()
        assert errors(at) == []
    keys = _keys(at)
    assert volunteer_day.NEXT_BOX in keys
    if volunteer_day.SPOTS_BOX in keys:
        assert keys.index(volunteer_day.NEXT_BOX) < keys.index(volunteer_day.SPOTS_BOX)
    card = next(b for b in _blocks(at.main) if b.key == volunteer_day.NEXT_BOX)
    assert any(str(getattr(b, "key", "") or "") == "vol-next-yes" for b in card if getattr(b, "type", "") == "button") \
        or _button(at, "vol-next-yes") is not None
    text = _plain(_texts(card))
    assert re.search(r"You're (one of \d+ volunteers|the only volunteer)", text)
